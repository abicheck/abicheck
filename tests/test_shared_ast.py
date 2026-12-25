# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""``scripts/shared_ast.py`` answers as ``ast`` does, once per source."""

from __future__ import annotations

import ast
import gc
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import shared_ast
from tests._workflow_files import read_repo_text

ROOT = Path(__file__).resolve().parent.parent
SOURCES = [
    "",
    "x = 1",
    "def f(a, *b, c=1, **d) -> int:\n    return [i for i in a if i]\n",
    "match x:\n    case {'a': 1, **r}: pass\n    case A(b=2) | [1, *_]: pass\n",
    "class A(B, k=1):\n    x: int = 1\n    async def g(self): yield f'{x!r:>{y}}'\n",
    read_repo_text(Path(ast.__file__)),
    read_repo_text(Path(__file__)),
]
if sys.version_info >= (3, 12):
    SOURCES.append("class A[T: int]: pass\ntype X[*Ts] = tuple[*Ts]\n")


@pytest.mark.parametrize("source", SOURCES)
def test_the_same_nodes_in_the_same_order(source: str) -> None:
    tree = shared_ast.parse(source, "a.py")
    assert ast.dump(tree, include_attributes=True) == ast.dump(
        ast.parse(source), include_attributes=True
    )
    for root in [tree, *tree.body]:
        for walk in (shared_ast.walk, shared_ast.walk, shared_ast.walk_once):
            assert [*map(id, walk(root))] == [*map(id, ast.walk(root))]


def test_one_tree_for_one_source() -> None:
    first = shared_ast.parse("shared = 1", filename="a.py")
    assert shared_ast.parse("shared = 1", "b.py") is first
    assert shared_ast.parse("shared = 2") is not first


@pytest.mark.parametrize(
    "options", [{"mode": "eval"}, {"type_comments": True}, {"feature_version": 11}]
)
def test_a_parse_with_options_is_not_shared(options: dict) -> None:
    trees = [shared_ast.parse("a", **options) for _ in range(2)]
    assert trees[0] is not trees[1]
    assert ast.dump(trees[0]) == ast.dump(ast.parse("a", **options))
    # Nor kept: only a shared tree has its nodes remembered.
    list(shared_ast.walk(trees[0]))
    assert trees[0] not in shared_ast._nodes


def test_a_syntax_error_names_the_file_of_its_own_call() -> None:
    for name in ("a.py", "b.py"):
        with pytest.raises(SyntaxError) as caught:
            shared_ast.parse("def", name)
        assert caught.value.filename == name


@pytest.mark.parametrize(
    ("call", "shared", "collecting"),
    [("install()", True, False), ("install(False)", False, False)]
    + [("install(collect=True)", True, True)],
)
def test_install(call: str, shared: bool, collecting: bool) -> None:
    code = (
        f"import ast, gc\nfrom scripts import shared_ast\nshared_ast.{call}\n"
        "print(ast.parse('a') is ast.parse('a'), gc.isenabled(),"
        " len(list(ast.walk(ast.parse('a')))))"
    )
    run = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True
    )
    assert run.stdout.split() == [str(shared), str(collecting), "4"], run.stderr
    assert gc.isenabled(), "only the process that asked"


@pytest.mark.parametrize(
    ("available", "shared"), [(None, False), (11.9, False), (12.0, True)]
)
def test_the_tests_share_trees_only_with_memory_to_spare(
    monkeypatch: pytest.MonkeyPatch, available: float | None, shared: bool
) -> None:
    from abicheck import process_resources
    from tests import pytest_marker_prefilter

    class Config:
        def getoption(self, name: str) -> str:
            return "repo_scan"

    calls: list[dict] = []
    monkeypatch.setenv("PYTEST_XDIST_WORKER_COUNT", "4")
    monkeypatch.setattr(process_resources, "available_mem_gib", lambda: available)
    monkeypatch.setattr(shared_ast, "install", lambda **kw: calls.append(kw))
    pytest_marker_prefilter.share_trees(Config())
    assert calls == ([{"collect": True}] if shared else [])
