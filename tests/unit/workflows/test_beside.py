# SPDX-License-Identifier: Apache-2.0
"""Work done in a child beside this process answers as it would here."""

from __future__ import annotations

import os
import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest

from abicheck.errors import SnapshotError
from abicheck.workflows import pair_evidence, side_isolation
from abicheck.workflows.side_isolation import beside

linux = pytest.mark.skipif(
    not side_isolation.isolation_supported(), reason="needs fork"
)


@pytest.fixture
def alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """The test runner may have threads of its own; the children take no lock."""
    # Model a single thread without bypassing the platform check in fork_is_safe.
    monkeypatch.setattr(
        side_isolation, "threading", SimpleNamespace(active_count=lambda: 1)
    )
    monkeypatch.setenv("ABICHECK_SIDE_PROCESSES", "1")


def _raise(error: BaseException) -> Any:
    raise error


@linux
def test_the_child_works_while_the_body_does(alone: None) -> None:
    with beside(lambda: (os.getpid(), [1, 2]), worth_it=True) as result:
        body = os.getpid()
        child, value = result()
    assert value == [1, 2]
    assert child != body


@pytest.mark.parametrize("worth_it", [True, False])
def test_an_error_is_raised_where_the_result_is_asked_for(
    alone: None, worth_it: bool
) -> None:
    reached = []
    with pytest.raises(SnapshotError, match="broken"):
        with beside(lambda: _raise(SnapshotError("broken")), worth_it=worth_it) as r:
            reached.append(1)
            r()
    assert reached == [1]


@linux
def test_a_child_that_dies_is_answered_for_here(alone: None) -> None:
    here = os.getpid()

    def fn() -> int:
        if os.getpid() != here:
            os._exit(9)
        return 7

    with beside(fn, worth_it=True) as result:
        assert result() == 7


@linux
def test_a_failing_body_does_not_wait_for_the_child(alone: None) -> None:
    started = time.monotonic()
    with pytest.raises(ValueError, match="body"):
        with beside(lambda: time.sleep(60), worth_it=True):
            raise ValueError("body")
    assert time.monotonic() - started < 30


def test_windows_runs_even_large_work_here(
    alone: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(side_isolation, "sys", SimpleNamespace(platform="win32"))
    with beside(os.getpid, worth_it=True) as result:
        assert result() == os.getpid()


@pytest.mark.parametrize("why", ["small", "threads", "switched off"])
def test_no_child_where_one_is_not_wanted(
    monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    monkeypatch.setattr(side_isolation, "fork_child", lambda *a, **k: 1 / 0)
    if why == "switched off":
        monkeypatch.setenv("ABICHECK_SIDE_PROCESSES", "0")
    release = threading.Event()
    other = threading.Thread(target=release.wait)
    if why == "threads":
        other.start()
    try:
        with beside(os.getpid, worth_it=why != "small") as result:
            assert result() == os.getpid()
    finally:
        release.set()


def _side(exports: int, **more: Any) -> Any:
    return SimpleNamespace(
        elf=SimpleNamespace(symbols=[None] * exports), from_headers=True, **more
    )


@pytest.mark.parametrize("exports", [1, pair_evidence._FORK_EXPORTS])
def test_findings_keep_their_order(
    alone: None, monkeypatch: pytest.MonkeyPatch, exports: int
) -> None:
    """What the caller had, then the exports, then the build evidence."""
    from abicheck import l0_export_delta
    from abicheck.buildsource import evidence_report

    monkeypatch.setattr(
        l0_export_delta,
        "fold_l0_hard_removals",
        lambda old, new, lang, extra, **k: [*(extra or []), "export"],
    )
    monkeypatch.setattr(
        evidence_report,
        "prepare_embedded_build_source",
        lambda *a, **k: (["build"], [{"row": 1}], {"m": 1}, ["build"]),
    )
    folded = pair_evidence.fold_pair_evidence(
        _side(exports),
        _side(exports),
        collect_mode="off",
        extra_changes=["given"],  # type: ignore[list-item]
        policy_file=None,
        lang="c++",
        abi3_floor=None,
    )
    assert folded.extra_changes == ["given", "export", "build"]
    assert folded.layer_coverage_rows == [{"row": 1}]
