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
import sys
import threading
from contextlib import ExitStack, contextmanager
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Any

import pytest

from abicheck.buildsource.header_graph_ast_projection import HeaderGraphBisectionMemo
from abicheck.compile_context import CompileContext
from abicheck.deadline import (
    CancelToken,
    DeadlineExceeded,
    ProcessCancelled,
    cancel_scope,
    check,
    current_cancel_token,
    deadline_scope,
)
from abicheck.storage.ast_handoff import DEFERRED, AstHandoff, ast_handoff_scope
from abicheck.storage.derived_ast import DerivedAstArtifact
from tests._abicheck_subprocess import abicheck_command
from tests._elf_capability import freestanding_dso_driver

_HEADERS = {
    # Make this specialization complete in the first document on both
    # libc++ and libstdc++. The constexpr case exercises completion.
    "templates": (
        "#include <vector>\nstruct P { int x; };\n"
        'static_assert(sizeof(std::vector<P>) > 0, "complete");\nstd::vector<P> f();\n'
    ),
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
#: written again with the specialization completed, unless CastXML says so before
#: clang starts.
_CLANG_RUNS = {"templates": {1}, "inline": {1}, "constexpr": {1, 2}}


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


@pytest.mark.parametrize("dumps", [2, 3, 5])
def test_dumps_of_one_header_set_never_wait_in_a_circle(dumps: int) -> None:
    """Libraries of a release share a castxml run and a header-graph slot.

    The dump that runs castxml waits for its own graph. That graph waits for the
    slot, and the slot's holder waits for its dump, which waits for castxml.
    Every choice of who gets castxml and who gets the slot must finish.
    """
    for castxml_owner in range(dumps):
        memo, slot_taken = HeaderGraphBisectionMemo(), threading.Event()
        castxml, errors = threading.Event(), []

        def graph(number: int, handoff: AstHandoff) -> None:
            if number:
                slot_taken.wait()
            with ast_handoff_scope(handoff), ExitStack() as held:
                memo.enter(held, "headers")
                slot_taken.set()
                handoff.hand_over(DerivedAstArtifact(), lambda _path, _tree: None)

        def dump(number: int, handoff: AstHandoff) -> None:
            if number == castxml_owner:
                handoff.wait_stored()
                castxml.set()
            while not castxml.wait(0.01):
                check()
            handoff.finish()

        def run(work: Any, number: int, handoff: AstHandoff) -> None:
            try:
                with deadline_scope(5):
                    work(number, handoff)
            except DeadlineExceeded as exc:
                errors.append((castxml_owner, work.__name__, number, exc))

        threads = [
            threading.Thread(target=run, args=(work, number, handoff), daemon=True)
            for number, handoff in enumerate(AstHandoff() for _ in range(dumps))
            for work in (graph, dump)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(20)
        assert not errors
        assert not any(thread.is_alive() for thread in threads)


def _parse_context(library: Path) -> tuple[str, CompileContext | None]:
    # A Windows Clang cannot prefetch until its target is known. The
    # handoff tests know it from the producer, before the export scan.
    magic = library.read_bytes()[:4]
    if magic == b"\xcf\xfa\xed\xfe":
        return "macho", None
    if magic[:2] == b"MZ":
        triple = subprocess.check_output(["g++", "-dumpmachine"], text=True).strip()
        return "pe", CompileContext(gcc_option_tokens=(f"--target={triple}",))
    if sys.platform != "win32":
        return "elf", None
    driver = freestanding_dso_driver()
    target = tuple(flag for flag in driver if flag.startswith("--target="))
    return "elf", CompileContext(gcc_path=driver[0], gcc_option_tokens=target)


def _dump(
    monkeypatch: pytest.MonkeyPatch, header: Path, library: Path, *, shared: bool
) -> tuple[dict[str, Any], int]:
    """The snapshot, and how many times clang wrote an AST for it."""
    from abicheck.extract.headers.clang import backend
    from abicheck.serialization import save_snapshot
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
        fmt, context = _parse_context(library)
        snapshot = run_dump(library, fmt, [header], [], "1.0", "c++", compile=context)
    # The stored document: a flat one has no place for a Mach-O image's sizes.
    out = header.parent / f"snapshot-{shared}.json"
    save_snapshot(snapshot, out)
    document = json.loads(out.read_text(), object_hook=_without_time)
    return document, sum("-ast-dump=json" in cmd for cmd in runs)


def _without_time(node: dict[str, Any]) -> dict[str, Any]:
    node.pop("created_at", None)
    return node


def _library(tmp_path: Path, name: str) -> tuple[Path, Path]:
    header = tmp_path / "api.hpp"
    header.write_text("#pragma once\n" + _HEADERS[name])
    source = tmp_path / "api.cpp"
    source.write_text('#include "api.hpp"\nint exported() { return 0; }\n')
    library = tmp_path / "libapi.so"
    # Exercise the host parser, including Mach-O on Apple silicon. Only
    # Windows uses freestanding ELF for headers without a standard library.
    driver = (
        freestanding_dso_driver()
        if sys.platform == "win32" and name != "templates"
        else ["g++"]
    )
    subprocess.run(
        [*driver, "-shared", "-fPIC", "-g", str(source), "-o", str(library)], check=True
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
    assert runs in _CLANG_RUNS[name]


@pytest.mark.integration
@pytest.mark.parametrize("stream_mib", ["0", "4096"])
@pytest.mark.parametrize("bad", [("b.hpp",), ("a.hpp", "d.hpp")])
def test_a_dump_that_drops_headers_still_shares_one_tree(
    bad: tuple[str, ...],
    stream_mib: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Every library whose directory holds a header that cannot be parsed alone:
    the rest was parsed, and its tree built, once for the dump and once more for
    the graph, both at the same time."""
    if not all(map(shutil.which, ("castxml", "clang++", "g++"))):
        pytest.skip("needs castxml, clang++ and g++")
    monkeypatch.setenv("ABICHECK_HEADER_GRAPH_STREAM_MIN_MIB", stream_mib)
    _, library = _library(tmp_path, "inline")
    headers = tmp_path / "include"
    headers.mkdir()
    for name in ("a.hpp", "b.hpp", "c.hpp", "d.hpp"):
        body = f"struct S_{name[0]} {{ int v; }};\nS_{name[0]} f_{name[0]}(int);\n"
        error = "#error unsupported\n" if name in bad else ""
        (headers / name).write_text(error + body)
    trees: list[int] = []
    for name in ("load", "loads"):

        def counting(*args: Any, real: Any = getattr(json, name), **kw: Any) -> Any:
            tree = real(*args, **kw)
            if isinstance(tree, dict) and tree.get("kind") == "TranslationUnitDecl":
                trees.append(1)
            return tree

        monkeypatch.setattr(json, name, counting)
    shared, runs = _dump(monkeypatch, headers, library, shared=True)
    built = len(trees)
    alone, _ = _dump(monkeypatch, headers, library, shared=False)
    assert shared == alone
    assert "S_c" in json.dumps(shared) and "S_a" not in json.dumps(shared) * (
        "a.hpp" in bad
    )
    if sys.platform != "win32":
        # All of them, which fails, and the ones that are left.
        assert runs == 2
        assert built == 1


@pytest.mark.integration
@pytest.mark.parametrize("suffix", [".h", ".hh", ".hpp"])
@pytest.mark.parametrize("lang", [None, "c++"])
def test_the_join_builds_the_only_tree_whatever_names_the_language(
    suffix: str,
    lang: str | None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A ``.h`` with C++ in it is looked up as C first and stored as C++; the
    graph then waited for the C document and read the C++ one again (12 s a
    side on oneDAL)."""
    if not all(map(shutil.which, ("castxml", "clang++", "g++"))):
        pytest.skip("needs castxml, clang++ and g++")
    from abicheck.workflows.dump.native import run_dump

    monkeypatch.setenv("ABICHECK_AST_FRONTEND", "castxml")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("ABICHECK_HEADER_GRAPH_STREAM_MIN_MIB", "0")
    offered: list[object] = []
    real = AstHandoff.offer

    def offer(self: AstHandoff, entry: Path, tree: Any) -> None:
        real(self, entry, tree)
        offered.append(self._finished.is_set())

    monkeypatch.setattr(AstHandoff, "offer", offer)
    _, library = _library(tmp_path, "inline")
    header = tmp_path / f"entry{suffix}"
    # What only C++ can read sits in an included file, as in ``daal.h``.
    header.write_text('#include <cstddef>\n#include "api.hpp"\n')
    fmt, context = _parse_context(library)
    if context:
        # Supply the freestanding ELF target's C++ include separately so
        # that the initial C parse of entry.h still cannot resolve it.
        cxx = tmp_path / "cxx"
        cxx.mkdir()
        (cxx / "cstddef").write_text(
            "namespace std { using size_t = __SIZE_TYPE__; }\n"
        )
        context = CompileContext(
            gcc_path=context.gcc_path,
            gcc_option_tokens=(*context.gcc_option_tokens, "-cxx-isystem", str(cxx)),
        )
    snapshot = run_dump(library, fmt, [header], [], "1.0", lang, compile=context)
    assert snapshot.declarations.functions
    assert offered == [True]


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


@pytest.mark.integration
@pytest.mark.parametrize("name", sorted(_HEADERS))
def test_release_sides_of_one_header_tree_do_not_wait_for_each_other(
    name: str, tmp_path: Path
) -> None:
    """The castxml pass both sides share waits for one side's graph. That graph
    must not wait for the other's, which waits for a dump that needs the pass."""
    if not all(map(shutil.which, ("castxml", "clang++", "g++"))):
        pytest.skip("needs castxml, clang++ and g++")
    header, library = _library(tmp_path, name)
    for side in ("old", "new"):
        (tmp_path / side).mkdir()
        for member in ("libone.so", "libtwo.so"):
            shutil.copy(library, tmp_path / side / member)
    for processes in ("0", "1"):
        env = {
            **os.environ,
            "XDG_CACHE_HOME": str(tmp_path / f"cache-{processes}"),
            "ABICHECK_MEMBER_PROCESSES": processes,
            "ABICHECK_SIDE_PROCESSES": "0",
        }
        sides = [str(tmp_path / side) for side in ("old", "new")]
        cmd = [*abicheck_command(), "compare", *sides, "-H", str(header)]
        # A circle never ends; a loaded macOS runner took over 120 s without one.
        done = subprocess.run(cmd, env=env, timeout=600, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("stream_mib", ["0", "4096"])
@pytest.mark.parametrize("name", sorted(_HEADERS))
def test_every_dump_takes_the_cache_locks_in_one_order(
    name: str, stream_mib: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Two processes that take two of these locks in opposite orders can wait
    for each other for good. So "held, then waited for" must have no cycle,
    over the dumps of one request and a request that finds the cache filled."""
    if not all(map(shutil.which, ("castxml", "clang++", "g++"))):
        pytest.skip("needs castxml, clang++ and g++")
    from abicheck.storage import cross_process_lock
    from abicheck.storage.header_ast_cache import ast_acquisition_scope
    from abicheck.workflows.dump.native import run_dump

    waits: set[tuple[str, str]] = set()
    held: dict[str, list[int]] = {}
    real = cross_process_lock.single_flight

    @contextmanager
    def recorded(lock: str, **kwargs: Any) -> Any:
        me = threading.get_ident()
        waits.update((other, lock) for other, by in held.items() if me in by)
        with real(lock, **kwargs):
            held.setdefault(lock, []).append(me)
            try:
                yield
            finally:
                held[lock].remove(me)

    for module in list(sys.modules.values()):
        if getattr(module, "single_flight", None) is real:
            monkeypatch.setattr(module, "single_flight", recorded)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("ABICHECK_AST_FRONTEND", "castxml")
    monkeypatch.setenv("ABICHECK_HEADER_GRAPH_STREAM_MIN_MIB", stream_mib)
    header, library = _library(tmp_path, name)
    fmt, context = _parse_context(library)
    for _request in range(2):
        with ast_acquisition_scope():
            for version in ("1.0", "2.0"):
                run_dump(library, fmt, [header], [], version, "c++", compile=context)
    kinds = {tuple(lock.split(":")[0] for lock in pair) for pair in waits}
    assert {lock.split(":")[0] for lock in held} >= {"ast", "projection"}
    # A streamed document's projection is locked under the AST's lock.
    assert ("projection", "ast") not in kinds
    try:
        tuple(TopologicalSorter(_graph(waits)).static_order())
    except CycleError as exc:
        pytest.fail(f"locks taken in a circle: {exc.args[1]}")


def _graph(waits: set[tuple[str, str]]) -> dict[str, set[str]]:
    after: dict[str, set[str]] = {}
    for first, then in waits:
        after.setdefault(then, set()).add(first)
    return after


_A, _B = [Path("a.hpp")], [Path("b.hpp")]


def _clang_beside(
    handoff: AstHandoff, headers: list[Path], token: CancelToken | None = None
) -> tuple[list[Any], threading.Event, threading.Thread]:
    """A graph's clang: the names of each run, and what lets a run finish.

    Like ``run_bounded``, a run stops when its token is cancelled.
    """
    asked: list[Any] = []
    release = threading.Event()

    def run(names: Any) -> str:
        asked.append(names)
        while not release.wait(0.005):
            active = current_cancel_token()
            if active is not None and active.cancelled:
                raise ProcessCancelled()
        return "document"

    def work() -> None:
        try:
            with cancel_scope(token):
                asked.append(handoff.run_clang(headers, run))
        except ProcessCancelled:
            asked.append("cancelled")

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    while not asked and thread.is_alive() and handoff._completion is None:
        pass
    return asked, release, thread


@pytest.mark.parametrize("started", [True, False])
@pytest.mark.parametrize("names", [None, "names"])
def test_clang_runs_again_with_the_names_castxml_completes(
    started: bool, names: str | None
) -> None:
    handoff = AstHandoff()
    if not started:
        handoff.completing(_A)
    asked, release, thread = _clang_beside(handoff, _A)
    release_early = asked == ([None] if started else [])
    handoff.completing(_A)
    while handoff._running is not None:
        assert thread.is_alive()  # the run without names was stopped
    handoff.completed(names)
    handoff.completed("late")  # the first answer stays
    release.set()
    thread.join(5)
    assert release_early
    assert asked == [*([None] if started else []), names, "document"]


@pytest.mark.parametrize("completing", [_B, None])
def test_clang_keeps_a_run_that_castxml_says_nothing_about(
    completing: list[Path] | None,
) -> None:
    handoff = AstHandoff()
    asked, release, thread = _clang_beside(handoff, _A)
    if completing:
        handoff.completing(completing)
    handoff.completed()
    release.set()
    thread.join(5)
    assert asked == [None, "document"]


@pytest.mark.parametrize("waiting", [True, False])
def test_a_failed_dump_stops_the_clang_beside_it(waiting: bool) -> None:
    handoff, token = AstHandoff(), CancelToken()
    if waiting:
        handoff.completing(_A)
    asked, _release, thread = _clang_beside(handoff, _A, token)
    token.cancel()
    thread.join(5)
    assert asked == [*([] if waiting else [None]), "cancelled"]


@pytest.mark.integration
def test_no_clang_document_is_written_for_nobody(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """With named specializations clang's first document was compacted, stored
    and then dropped unread. One is stored now, and the snapshot is the same."""
    if not all(map(shutil.which, ("castxml", "clang++", "g++"))):
        pytest.skip("needs castxml, clang++ and g++")
    from abicheck.storage.json_compact import CompactedAst

    header, library = _library(tmp_path, "constexpr")
    stored: list[Path] = []
    real = CompactedAst.publish

    def publish(self: CompactedAst, cached: Path) -> Any:
        stored.append(cached)
        return real(self, cached)

    # CastXML's answer comes first, as it does where clang writes gigabytes.
    first = AstHandoff.run_clang

    def later(self: AstHandoff, headers: Any, run: Any) -> Any:
        for _ in range(3000):
            if self._completion is not None or self._finished.is_set():
                break
            threading.Event().wait(0.01)
        return first(self, headers, run)

    monkeypatch.setattr(CompactedAst, "publish", publish)
    monkeypatch.setattr(AstHandoff, "run_clang", later)
    shared, runs = _dump(monkeypatch, header, library, shared=True)
    assert (runs, len(stored)) == (1, 1)
    alone, _ = _dump(monkeypatch, header, library, shared=False)
    assert shared == alone
