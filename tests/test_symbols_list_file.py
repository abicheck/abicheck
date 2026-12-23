# Copyright 2026 Nikolay Petrov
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

"""One comment rule for every symbol-list file.

``consumers.required_symbols: ["@FILE"]`` and the public-symbols list both hold
one name per line with ``#`` comments. The documented form puts a comment after
a name (``docs/use/plugin-systems.md``); reading it as part of the name reports
a symbol the plugin still exports as missing.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.model import AbiSnapshot, Function, Visibility
from abicheck.serialization import snapshot_to_json
from abicheck.workflows.compare_configuration import load_required_symbols
from abicheck.workflows.compare_input_sources import (
    read_symbols_list,
    read_symbols_list_with_digest,
)

#: File text and the names it holds, written by hand.
FILES = [
    pytest.param("a\nb\n", ("a", "b"), id="plain"),
    pytest.param("a     # core entrypoint\nb\n", ("a", "b"), id="trailing"),
    pytest.param("a\t# tab\r\nb # crlf\r\n", ("a", "b"), id="tab-and-crlf"),
    pytest.param("# head\n   # indented\n\na #\n", ("a",), id="comment-lines"),
    pytest.param("a #one # two\n", ("a",), id="second-hash"),
    pytest.param("  a  \n", ("a",), id="indented-name"),
    pytest.param("ns::f(int, char)  # C++\n", ("ns::f(int, char)",), id="spaces"),
    pytest.param("f#thunk\ng#1 # note\n", ("f#thunk", "g#1"), id="hash-in-name"),
    pytest.param("# nothing\n", (), id="only-comments"),
]


@pytest.mark.parametrize(("text", "names"), FILES)
def test_every_symbol_list_reader_agrees(
    tmp_path: Path, text: str, names: tuple[str, ...]
) -> None:
    path = tmp_path / "host.syms"
    path.write_bytes(text.encode())
    digest = hashlib.sha256(text.encode()).hexdigest()
    assert read_symbols_list(path) == names
    assert read_symbols_list_with_digest(path) == (names, digest)
    assert load_required_symbols((f"@{path}",)) == (names, names, digest, str(path))


@pytest.mark.parametrize(
    ("kept", "missing"), [(("init", "run"), []), (("init",), ["run"])]
)
def test_a_commented_entrypoint_is_checked_by_name(
    tmp_path: Path, kept: tuple[str, ...], missing: list[str]
) -> None:
    """A kept entry point is found; one that is really gone is still missing."""

    def snapshot(name: str, symbols: tuple[str, ...]) -> str:
        path = tmp_path / name
        functions = [
            Function(name=s, mangled=s, return_type="int", visibility=Visibility.PUBLIC)
            for s in symbols
        ]
        snap = AbiSnapshot(library="libp.so", version="1", functions=functions)
        path.write_text(snapshot_to_json(snap), encoding="utf-8")
        return str(path)

    syms = tmp_path / "host.syms"
    syms.write_text("init\nrun     # core entrypoint\n", encoding="utf-8")
    report = tmp_path / "r.json"
    result = CliRunner().invoke(
        main,
        [
            "compare",
            snapshot("old.json", ("init", "run")),
            snapshot("new.json", kept),
            "--set",
            f"consumers.required_symbols={json.dumps([f'@{syms}'])}",
            "-o",
            f"json={report}",
        ],
    )
    assert report.exists(), result.output
    contract = json.loads(report.read_text())["required_symbol_contract"]
    assert contract["missing_entrypoints"] == missing
