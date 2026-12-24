"""``scripts/verify.py --jobs``: same results as a serial run, none lost."""

from __future__ import annotations

import sys
import threading
from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import verify  # noqa: E402
import verify_jobs  # noqa: E402

#: Stands in for ``verify.py``: reads its own ``--only`` and ``--json``.
FAKE = """
import json, pathlib, sys, time
args = dict(zip(sys.argv[1::2], sys.argv[2::2]))
name, receipt = args["--only"], pathlib.Path(args["--json"])
seen = pathlib.Path({seen!r})
(seen / name).touch()
if name.startswith("meets"):
    deadline = time.monotonic() + 60
    while len(list(seen.glob("meets*"))) < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(list(seen.glob("meets*"))) == 2
print("first line of", name)
if name == "dies":
    sys.exit(3)
if name == "garbled":
    receipt.write_text("{{")
    sys.exit(0)
status = {{"bad": "failed", "absent": "skipped"}}.get(name, "passed")
receipt.write_text(json.dumps(
    {{"checks": [{{"name": name, "status": status, "duration_s": 1.0}}]}}
))
print("last line of", name)
sys.exit(status != "passed")
"""


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    script = tmp_path / "fake.py"
    seen = tmp_path / "seen"
    seen.mkdir()
    script.write_text(FAKE.format(seen=str(seen)), encoding="utf-8")
    monkeypatch.setattr(verify_jobs, "VERIFY", script)
    here: list[str] = []

    def run_here(step: SimpleNamespace, junit_dir: None) -> dict[str, object]:
        assert threading.current_thread() is threading.main_thread()
        here.append(step.name)
        return {"name": step.name, "status": "passed", "duration_s": 0.0}

    def go(names: list[str], jobs: int) -> tuple[list[dict[str, object]], list[str]]:
        args = Namespace(jobs=jobs, profile="pr", junit_dir=None)
        steps = [SimpleNamespace(name=name) for name in names]
        results = verify_jobs.run_steps(steps, args, run_here)
        return results, here

    return go


def test_every_step_keeps_its_own_status_and_place(run, capfd) -> None:
    names = ["good", "bad", "absent", "dies", "garbled", "last"]
    results, here = run(names, 3)
    assert [r["name"] for r in results] == names
    assert [r["status"] for r in results] == [
        "passed",
        "failed",
        "skipped",
        "failed",
        "failed",
        "passed",
    ]
    assert here == []
    out = capfd.readouterr().out
    for name in names:
        assert f"--- {name}: started" in out
        assert f"first line of {name}" in out
    assert "first line of good\nlast line of good\n" in out.replace("\r\n", "\n")


def test_steps_run_at_the_same_time(run) -> None:
    """Each of the two waits for the other to have started."""
    results, _ = run(["meets-1", "meets-2"], 2)
    assert [r["status"] for r in results] == ["passed", "passed"]


def test_a_timed_step_runs_here_after_the_others(run, tmp_path) -> None:
    results, here = run(["repo-facts", "good", "complexity-bench"], 4)
    assert here == ["repo-facts", "complexity-bench"]
    assert [r["name"] for r in results] == ["repo-facts", "good", "complexity-bench"]


def test_one_job_starts_no_process(run, tmp_path) -> None:
    results, here = run(["good", "bad"], 1)
    assert here == ["good", "bad"]
    assert not list((tmp_path / "seen").iterdir())


def test_the_steps_that_run_alone_exist() -> None:
    assert verify_jobs.ALONE <= {step.name for step in verify.STEPS}


@pytest.mark.parametrize("code", ["raise SystemExit(0)", "raise SystemExit(1)"])
def test_verify_reports_what_its_step_processes_did(
    code: str, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Through ``main``: real child ``verify.py`` processes for a real, quick
    step, and the exit code of the whole run."""
    argv = [
        "--profile",
        "pr",
        "--jobs",
        "2",
        "--only",
        "schema-sync,agent-skills-generated",
    ]
    seen: list[list[str]] = []
    real = verify_jobs._run_apart

    def spy(name: str, child: list[str], folder: Path) -> dict[str, object]:
        seen.append([*child])
        if name == "schema-sync":
            child = [sys.executable, "-c", code]
        return real(name, child, folder)

    monkeypatch.setattr(verify_jobs, "_run_apart", spy)
    # The replaced process writes no receipt: a lost result is a failure even
    # when it exited 0.
    assert verify.main(argv) == 1
    assert len(seen) == 2
    out = capfd.readouterr().out
    assert "1 passed, 1 failed, 0 skipped" in out
