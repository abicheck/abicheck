# SPDX-License-Identifier: Apache-2.0
"""Layouts measured beside the dump are the ones measured after it."""

from __future__ import annotations

import copy
import itertools
import shutil
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

from abicheck.extract.headers import early_layouts, layout_prober
from abicheck.extract.headers.early_layouts import (
    EarlyLayouts,
    early_layouts_scope,
    headers_parsed,
)
from abicheck.extract.headers.guarded_layouts import attach_guarded_layouts
from abicheck.extract.headers.layout_prober import _Reply
from abicheck.model import AbiSnapshot, RecordType
from abicheck.process_resources import THREAD_BUDGET

needs_castxml = pytest.mark.skipif(
    shutil.which("castxml") is None, reason="needs castxml"
)

HEADER = """\
#ifdef WIDE
#define N 64
#else
#define N 8
#endif
#ifdef BAD
#error unsupported
#endif
struct Vec { char d[N]; };
struct Holder { Vec v; };
struct Dep {
#ifdef BAD
  int b;
#endif
  char d[N];
};
struct Plain { int i; };
"""


def _snapshot(*names: str) -> AbiSnapshot:
    records = [RecordType(name=name, kind="struct", size_bits=64) for name in names]
    snap = AbiSnapshot(library="lib.so", version="1", types=records)
    snap.from_headers = True
    snap.ast_producer = "castxml"
    return snap


def test_a_reply_stands_for_fewer_questions_unless_one_caused_an_error() -> None:
    subsets = [frozenset(c) for n in range(4) for c in itertools.combinations("abc", n)]
    for asked, wanted, caused, stopped in itertools.product(
        subsets, subsets, (False, True), (False, True)
    ):
        reply = _Reply(asked, {}, frozenset({"x"}), stopped, caused)
        same = not stopped and wanted <= asked and (not caused or wanted == asked)
        assert reply.covers(wanted) is same


@pytest.mark.integration
@needs_castxml
@pytest.mark.parametrize(
    ("wrong", "reused"),
    [
        # An error of the header alone is in every run, as in ``svs/core/core.h``.
        ('static_assert(sizeof(int) == 1, "documentation only");\n', True),
        # Only the question about ``Bad<int>`` instantiates this one.
        ("template <class T> struct Bad { typename T::none x; };\n", False),
        # The compiler quotes the line, and with it the word.
        (
            "template <class T> struct Bad { typename T::none x; }; // a warning: b\n",
            False,
        ),
        # The warning gets the note about ``Bad<int>``, the error after it none.
        (
            "template <class T> struct Bad {\n  int s = sizeof(T) << 99;\n"
            "  int a[1 / (sizeof(T) > 99)];\n  typename T::none x; };\n",
            False,
        ),
    ],
)
@pytest.mark.parametrize("msvc_diagnostics", [False, True])
def test_an_error_of_the_headers_alone_does_not_repeat_the_runs(
    wrong: str,
    reused: bool,
    tmp_path: Path,
    runs: list[str],
    msvc_diagnostics: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if msvc_diagnostics:
        # Clang also prints the instantiation note in file(line,column) form.
        counted = layout_prober.run_bounded

        def msvc(command: Any, **kwargs: Any) -> Any:
            return counted(
                [command[0], "-fdiagnostics-format=msvc", *command[1:]], **kwargs
            )

        monkeypatch.setattr(layout_prober, "run_bounded", msvc)
    header = tmp_path / "api.h"
    guard = "template <class T> struct Bad {\n#ifdef WIDE\n  int w;\n#endif\n"
    header.write_text(HEADER + wrong.replace("template <class T> struct Bad {", guard))
    alone = _snapshot("Vec", "Plain")
    attach_guarded_layouts(alone, [header])
    early = EarlyLayouts([header], [], None)
    early.start(_snapshot("Vec", "Plain", "Dep", "Bad<int>"))
    known = early.known()
    assert known is not None
    assert all(reply.errors for reply in known.replies.runs.values())
    before = len(runs)
    snap = _snapshot("Vec", "Plain")
    attach_guarded_layouts(snap, [header], known=known)
    early.close()
    assert snap.conditional_fields == alone.conditional_fields
    assert (len(runs) == before) is reused


@pytest.fixture
def runs(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The thread of every compiler run of a prober."""
    seen: list[str] = []
    real = layout_prober.run_bounded

    def counting(command: Any, **kwargs: Any) -> Any:
        seen.append(threading.current_thread().name)
        return real(command, **kwargs)

    monkeypatch.setattr(layout_prober, "run_bounded", counting)
    return seen


def test_a_note_after_any_complaint_of_the_instantiation_counts() -> None:
    warning = "a.h:2:3: warning: shift count\n"
    error = "a.h:3:3: error: no type\n"
    note = "/work/probe.cpp:{}:9: note: in instantiation of 'Bad<int>' requested here\n"
    for said in itertools.permutations((warning, error)):
        for at, (line, caused) in itertools.product(range(2), ((1, False), (2, True))):
            parts = list(said)
            parts.insert(at + 1, note.format(line))
            errors, found = layout_prober._header_errors("".join(parts), 2)
            assert (errors, found) == ({error.strip()}, caused)
    assert layout_prober._header_errors(warning + note.format(2), 2) == (set(), False)


@pytest.mark.integration
@needs_castxml
@pytest.mark.parametrize(
    "final",
    [
        ("Vec", "Holder", "Dep", "Plain"),
        ("Vec", "Holder", "Plain"),  # scoping dropped one
        ("Vec",),
        ("Plain",),
        # Named after the parse: the early call never asked about it.
        ("Vec", "Holder", "Dep", "Plain", "Late"),
    ],
)
def test_the_result_does_not_depend_on_the_early_call(
    final: tuple[str, ...], tmp_path: Path, runs: list[str]
) -> None:
    header = tmp_path / "api.h"
    header.write_text(HEADER + "struct Late { char d[N]; };\n")
    alone = _snapshot(*final)
    attach_guarded_layouts(alone, [header])
    needed = len(runs)
    runs.clear()

    early = EarlyLayouts([header], [], None)
    parsed = _snapshot("Vec", "Holder", "Dep", "Plain")
    with early_layouts_scope(early):
        headers_parsed(parsed)
    assert parsed.conditional_fields == {}
    snap = _snapshot(*final)
    known = early.known()
    assert known is not None
    before = len(runs)
    attach_guarded_layouts(snap, [header], known=known)
    early.close()
    assert snap.conditional_fields == alone.conditional_fields
    if final == ("Vec", "Holder", "Dep", "Plain"):
        assert len(runs) == before == needed > 0
    assert len(runs) - before <= needed


def test_a_failed_early_call_leaves_the_work_to_the_last_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("no")

    monkeypatch.setattr(early_layouts, "attach_guarded_layouts", broken)
    early = EarlyLayouts([Path("a.h")], [], None)
    early.start(_snapshot("S"))
    assert early.known() is None
    early.close()


def test_nothing_starts_without_headers_threads_or_a_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[AbiSnapshot] = []
    monkeypatch.setattr(EarlyLayouts, "_ask", lambda self, snap: asked.append(snap))
    headers_parsed(_snapshot("S"))
    binary = _snapshot("S")
    binary.from_headers = False
    given = copy.deepcopy(_snapshot("S"))
    given.conditional_fields = {"S": {"x": {"guard": "A"}}}
    for snap in (binary, given):
        early = EarlyLayouts([Path("a.h")], [], None)
        early.start(snap)
        assert early.known() is None
        early.close()

    monkeypatch.setattr(type(THREAD_BUDGET), "grant", lambda self, requested: 0)
    early = EarlyLayouts([Path("a.h")], [], None)
    early.start(_snapshot("S"))
    assert early.known() is None
    early.close()
    assert asked == []


def test_a_thread_that_cannot_start_does_not_stop_the_dump(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refused(*_args: Any) -> None:
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", refused)
    early = EarlyLayouts([Path("a.h")], [], None)
    early.start(_snapshot("S"))
    assert early.known() is None
    early.close()


@pytest.mark.integration
@needs_castxml
def test_closing_stops_what_still_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every compiler run, also those of the prober's own threads."""
    started = threading.Event()
    real = layout_prober.run_bounded

    def endless(command: Any, **kwargs: Any) -> Any:
        if "-UWIDE" in command or "-DWIDE=1" in command:
            started.set()
            command = [sys.executable, "-c", "import time; time.sleep(600)"]
        return real(command, **kwargs)

    monkeypatch.setattr(layout_prober, "run_bounded", endless)
    header = tmp_path / "api.h"
    header.write_text(HEADER)
    early = EarlyLayouts([header], [], None)
    early.start(_snapshot("Vec"))
    assert started.wait(10)
    closing = threading.Thread(target=early.close, daemon=True)
    closing.start()
    closing.join(10)
    assert not closing.is_alive()
