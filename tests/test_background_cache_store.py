from __future__ import annotations

import os
import sys

import pytest

from abicheck.workflows.dump.cache import background_store as bs

#: What a stored entry does, so the store is kept (it is off by default).
pytestmark = pytest.mark.usefixtures("persistent_cache")

linux_only = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="fork path is Linux-only"
)


def test_outside_the_scope_a_store_runs_inline():
    ran: list[int] = []
    bs.run_store(lambda: ran.append(os.getpid()))
    assert ran == [os.getpid()]


@pytest.mark.parametrize(
    "env", [{bs.BACKGROUND_ENV: "0"}, {"ABICHECK_TEMPORARY_SNAPSHOT_DIR": "/x"}]
)
def test_an_opt_out_keeps_the_store_inline(monkeypatch, env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    ran: list[int] = []
    with bs.background_stores():
        bs.run_store(lambda: ran.append(os.getpid()))
    assert ran == [os.getpid()]


@linux_only
def test_a_forked_store_writes_its_snapshot_of_state_and_the_scope_waits(
    tmp_path, monkeypatch
):
    monkeypatch.delenv(bs.BACKGROUND_ENV, raising=False)
    monkeypatch.setattr(bs.threading, "active_count", lambda: 1)
    state = {"v": "as-extracted"}
    out = tmp_path / "entry"
    with bs.background_stores():
        bs.run_store(lambda: out.write_text(state["v"]))
        state["v"] = "mutated-after-store"  # parent change never reaches the child
    assert out.read_text() == "as-extracted"
    assert bs._PENDING == []


@linux_only
def test_a_lookup_wait_drains_every_pending_child(tmp_path, monkeypatch):
    monkeypatch.delenv(bs.BACKGROUND_ENV, raising=False)
    monkeypatch.setattr(bs.threading, "active_count", lambda: 1)
    with bs.background_stores():
        for i in range(3):
            bs.run_store(lambda i=i: (tmp_path / str(i)).write_text("x"))
        bs.wait_for_pending_stores()
        assert sorted(p.name for p in tmp_path.iterdir()) == ["0", "1", "2"]
        assert bs._PENDING == []


@linux_only
def test_a_failed_fork_falls_back_inline(monkeypatch):
    monkeypatch.delenv(bs.BACKGROUND_ENV, raising=False)
    monkeypatch.setattr(bs.threading, "active_count", lambda: 1)
    monkeypatch.setattr(bs.os, "fork", lambda: (_ for _ in ()).throw(OSError("no")))
    ran: list[int] = []
    with bs.background_stores():
        bs.run_store(lambda: ran.append(1))
    assert ran == [1]


@linux_only
def test_a_failing_child_and_a_vanished_child_leave_nothing_pending(monkeypatch):
    monkeypatch.delenv(bs.BACKGROUND_ENV, raising=False)
    monkeypatch.setattr(bs.threading, "active_count", lambda: 1)

    def boom() -> None:
        raise RuntimeError("store failed")

    with bs.background_stores():
        bs.run_store(boom)
        bs._PENDING.append(2**22 + 7)  # not our child: waitpid raises ChildProcessError
    assert bs._PENDING == []
