# SPDX-License-Identifier: Apache-2.0
"""One clang run serves the castxml join and the header graph.

The oracle for the snapshot is the same dump with the handoff off: each pass
then runs its own clang and reads its own copy of the AST.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import pytest

from abicheck.buildsource.header_graph_ast_projection import HeaderGraphBisectionMemo
from abicheck.deadline import DeadlineExceeded, deadline_scope
from abicheck.storage.ast_handoff import DEFERRED, AstHandoff, ast_handoff_scope
from abicheck.storage.derived_ast import DerivedAstArtifact
from tests._abicheck_subprocess import abicheck_command

_HEADERS = {
    "templates": "#include <vector>\nstruct P { int x; };\nstd::vector<P> f();\n",
    "inline": (
        "struct B { virtual ~B(); int g() const noexcept { return h(); }"
        " int h() const noexcept; };\ninline int twice(int v) { return v * 2; }\n"
    ),
    "constexpr": (
        "namespace n { template <class T> struct Box { T v; };"
        " constexpr int size = 3; Box<int> make(); }\n"
    ),
}
#: The third names a specialization no declaration completes: clang's document is
#: read, found incomplete, and written again with the specialization completed.
_CLANG_RUNS = {"templates": 1, "inline": 1, "constexpr": 3}


_Seen = list[tuple[Path, Any]]


def _handed_over(entry: Path | None) -> tuple[AstHandoff, _Seen, threading.Thread]:
    handoff, seen = AstHandoff(), _Seen()
    thread = threading.Thread(
        target=handoff.hand_over,
        args=(
            DerivedAstArtifact(DEFERRED, True, entry),
            lambda path, tree: seen.append((path, tree)),
        ),
    )
    thread.start()
    handoff.wait_stored()
    return handoff, seen, thread


def test_the_offered_tree_reaches_the_projector_once(tmp_path: Path) -> None:
    handoff, seen, thread = _handed_over(tmp_path / "a")
    handoff.offer(tmp_path / "other", "wrong document")
    assert seen == [] and thread.is_alive()
    handoff.offer(tmp_path / "a", "tree")
    thread.join(5)
    assert not thread.is_alive()
    handoff.offer(tmp_path / "a", "late")
    assert seen == [(tmp_path / "a", "tree")]


def test_the_wait_ends_with_the_dump_and_with_the_deadline() -> None:
    handoff, seen, thread = _handed_over(None)
    handoff.finish()
    thread.join(5)
    assert not thread.is_alive() and seen == []
    with deadline_scope(0.05), pytest.raises(DeadlineExceeded):
        AstHandoff().wait_stored()


def test_only_the_first_existing_document_is_deferred(tmp_path: Path) -> None:
    handoff = AstHandoff()
    document = tmp_path / "ast.json"
    assert handoff.first_offer(document) == (None,)
    document.write_text("{}")
    assert handoff.first_offer(document) == (DEFERRED,)
    assert handoff.first_offer(document) is None


@pytest.mark.parametrize("members", [2, 3, 5])
@pytest.mark.parametrize("producer", ["first", "last"])
def test_members_of_one_header_tree_never_wait_for_each_other(
    members: int, producer: str
) -> None:
    """Every member's graph queues for one slot, held until its dump is done.
    One dump produces the declarations of all, and waits for its own graph."""
    memo, handoffs = HeaderGraphBisectionMemo(), [AstHandoff() for _ in range(members)]
    produced = threading.Event()
    leader = 0 if producer == "first" else members - 1
    first_holds = threading.Event()
    errors: list[BaseException] = []

    def graph(index: int) -> None:
        handoff = handoffs[index]
        try:
            with (
                deadline_scope(10),
                ast_handoff_scope(handoff),
                ExitStack() as scope,
            ):
                if index:
                    first_holds.wait(5)
                memo.enter(scope, "headers")
                first_holds.set()
                handoff.hand_over(
                    DerivedAstArtifact(DEFERRED, True, None), lambda *_: None
                )
        except BaseException as exc:
            errors.append(exc)

    def dump(index: int) -> None:
        try:
            with deadline_scope(10):
                if index == leader:
                    handoffs[index].wait_stored()
                    produced.set()
                assert produced.wait(10)
        except BaseException as exc:
            errors.append(exc)
        finally:
            handoffs[index].finish()

    threads = [
        threading.Thread(target=work, args=(index,), daemon=True)
        for index in range(members)
        for work in (graph, dump)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
    assert errors == [] and not any(thread.is_alive() for thread in threads)


def test_an_uncontended_slot_keeps_the_dump_waiting_for_the_ast() -> None:
    """The dump reads the graph's AST only if it waits for it."""
    handoff = AstHandoff()
    with ast_handoff_scope(handoff), ExitStack() as scope:
        HeaderGraphBisectionMemo().enter(scope, "headers")
        with deadline_scope(0.05), pytest.raises(DeadlineExceeded):
            handoff.wait_stored()


def _dump(
    monkeypatch: pytest.MonkeyPatch, header: Path, library: Path, *, shared: bool
) -> tuple[dict[str, Any], int]:
    """The snapshot, and how many times clang wrote an AST for it."""
    from abicheck.extract.headers.clang import backend
    from abicheck.serialization import snapshot_to_dict
    from abicheck.workflows.dump import header_graph_prefetch as prefetch
    from abicheck.workflows.dump.native import run_dump

    runs: list[list[str]] = []
    real = backend.run_clang_ast

    def counting(cmd: list[str], **kwargs: Any) -> Any:
        runs.append(cmd)
        return real(cmd, **kwargs)

    with monkeypatch.context() as patch:
        patch.setenv("XDG_CACHE_HOME", str(header.parent / f"cache-{shared}"))
        patch.setenv("ABICHECK_AST_FRONTEND", "castxml")
        defaults = backend.clang_header_dump.__kwdefaults__
        patch.setitem(defaults, "run_ast", counting)
        if not shared:
            patch.setattr(prefetch, "AstHandoff", lambda: None)
        snapshot = snapshot_to_dict(
            run_dump(library, "elf", [header], [], "1.0", "c++")
        )
    snapshot.pop("created_at", None)
    text = json.dumps(snapshot, sort_keys=True)
    return json.loads(text), sum("-ast-dump=json" in cmd for cmd in runs)


def _without_time(node: dict[str, Any]) -> dict[str, Any]:
    node.pop("created_at", None)
    return node


def _library(tmp_path: Path, name: str) -> tuple[Path, Path]:
    header = tmp_path / "api.hpp"
    header.write_text("#pragma once\n" + _HEADERS[name])
    source = tmp_path / "api.cpp"
    source.write_text('#include "api.hpp"\nint exported() { return 0; }\n')
    library = tmp_path / "libapi.so"
    subprocess.run(
        ["g++", "-shared", "-fPIC", "-g", str(source), "-o", str(library)], check=True
    )
    return header, library


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(_HEADERS))
def test_a_dump_runs_clang_once_and_reads_the_same(
    name: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    if not all(map(shutil.which, ("castxml", "clang++", "g++"))):
        pytest.skip("needs castxml, clang++ and g++")
    header, library = _library(tmp_path, name)
    shared, runs = _dump(monkeypatch, header, library, shared=True)
    alone, _ = _dump(monkeypatch, header, library, shared=False)
    assert shared == alone
    assert runs == _CLANG_RUNS[name]


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(_HEADERS))
def test_the_dump_does_not_depend_on_the_size_the_graph_streams_from(
    name: str, tmp_path: Path
) -> None:
    """A streamed document gives the graph no tree, so nothing completed the
    entry it stored, and the dump lacked the specializations a header names."""
    if not all(map(shutil.which, ("castxml", "clang++", "g++"))):
        pytest.skip("needs castxml, clang++ and g++")
    header, library = _library(tmp_path, name)
    dumps = []
    for mib in ("0", "4096"):
        out = tmp_path / f"{mib}.json"
        env = {
            **os.environ,
            "XDG_CACHE_HOME": str(tmp_path / f"cache-{mib}"),
            "ABICHECK_HEADER_GRAPH_STREAM_MIN_MIB": mib,
        }
        command = abicheck_command("dump", str(library))
        subprocess.run(
            [*command, "-H", str(header), "-o", str(out)], env=env, check=True
        )
        dumps.append(json.loads(out.read_text(), object_hook=_without_time))
    assert dumps[0] == dumps[1]
