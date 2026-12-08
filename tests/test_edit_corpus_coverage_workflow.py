"""The integration workflow's edit-corpus floor judges only finished runs.

``needs.integration.result`` reads ``failure`` when one matrix leg failed and
another was cancelled, so the floor job once ran on a superseded run whose
corpus shard had been cancelled and failed with "no Linux shard uploaded
edit corpus coverage records". Each Linux shard now leaves a
``shard-N.done`` marker once its test command returned (never when the
step's timeout killed it); the floor is
judged only with every shard's marker. These tests execute the steps themselves.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from tests._workflow_exec import (
    find_run_step,
    have_bash,
    make_workspace,
    outside_is_intact,
    require_bash,
    run_step,
)
from tests._workflow_files import WORKFLOW_DIR, read_repo_text

pytestmark = pytest.mark.skipif(not have_bash(), reason="needs a real bash")

_NEEDS_POSIX_PROCESS_TOOLS = pytest.mark.skipif(
    shutil.which("nice") is None or shutil.which("setsid") is None,
    reason="the integration workflow's test command uses nice and setsid",
)

_WF = "integration.yml"
_CONFIG = yaml.safe_load(read_repo_text(WORKFLOW_DIR / _WF))
_SHARD_COUNT = _CONFIG["env"]["LINUX_INTEGRATION_SHARDS"]
_ALL_SHARDS = tuple(str(n) for n in range(1, int(_SHARD_COUNT) + 1))
_FLOOR = find_run_step(_WF, "edit-corpus-coverage", "Check the PR-tier floor")
_SHARD_REPORT = find_run_step(_WF, "integration", "Edit corpus coverage (Linux)")
_TEST_STEP = find_run_step(
    _WF, "integration", "Integration tests (Linux, with coverage)"
)


def _stub_python(tmp_path: Path, rc: int) -> Path:
    """A ``python`` on PATH that exits *rc*: the report CLI's outcome."""
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    (bindir / "python").write_text(f"#!/bin/sh\nexit {rc}\n", encoding="utf-8")
    (bindir / "python").chmod(0o755)
    return bindir


@pytest.mark.parametrize("shard", _ALL_SHARDS)
@pytest.mark.parametrize("test_rc", [0, 1, 3], ids=["pass", "fail", "error"])
@_NEEDS_POSIX_PROCESS_TOOLS
def test_a_returned_test_command_leaves_its_marker(
    tmp_path: Path, shard: str, test_rc: int
) -> None:
    # The marker says "the test command returned": the test step writes it
    # whatever the command's exit, and keeps that exit as its own. A step
    # its timeout kills never reaches the write (it also reads `failure`, so
    # no later step could tell it from a finished one).
    require_bash()
    ws = make_workspace(tmp_path)
    bindir = _stub_python(tmp_path, test_rc)
    result = run_step(
        _TEST_STEP,
        workspace=ws,
        env={"SHARD": shard, "PATH": f"{bindir}:/usr/bin:/bin"},
    )
    assert result.returncode == test_rc, result.stderr
    assert f"edit-corpus-coverage/shard-{shard}.done" in result.tree()
    assert outside_is_intact(tmp_path)


_NEEDS_PROC = pytest.mark.skipif(
    not Path("/proc/self/stat").exists(), reason="needs Linux /proc"
)


def _stub_script(tmp_path: Path, body: str) -> Path:
    """A ``python`` on PATH running *body* (a ``/bin/sh`` script)."""
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    (bindir / "python").write_text("#!/bin/sh\n" + body, encoding="utf-8")
    (bindir / "python").chmod(0o755)
    return bindir


@_NEEDS_PROC
def test_a_killed_test_command_leaves_no_marker(tmp_path: Path) -> None:
    # Negative control: the step shell killed mid-command (what a runner
    # timeout does) leaves no marker. The stub walks up to the shell running
    # the step body, wherever nice/setsid sit between.
    require_bash()
    ws = make_workspace(tmp_path)
    bindir = _stub_script(
        tmp_path,
        "p=$PPID\n"
        "while [ \"$p\" -gt 1 ] && ! tr '\\0' ' ' </proc/$p/cmdline | grep -q _step_body; do\n"
        "  p=$(cut -d' ' -f4 /proc/$p/stat)\n"
        "done\n"
        '[ "$p" -gt 1 ] && kill -TERM "$p"\n'
        "sleep 5\n",
    )
    result = run_step(
        _TEST_STEP,
        workspace=ws,
        env={"SHARD": "2", "PATH": f"{bindir}:/usr/bin:/bin"},
    )
    assert result.returncode != 0
    assert "edit-corpus-coverage/shard-2.done" not in result.tree()


@_NEEDS_PROC
def test_the_test_command_runs_niced_in_its_own_session(tmp_path: Path) -> None:
    # The tests run below the runner agent's priority, so a fully busy machine
    # still lets the agent heartbeat, and in their own session, so a signal a
    # test sends to "its" group or session cannot reach the runner. The load
    # sampler must neither delay the step's end nor outlive it.
    import time

    require_bash()
    ws = make_workspace(tmp_path)
    bindir = _stub_script(tmp_path, "awk '{print $19, $1, $6}' /proc/$$/stat\n")
    started = time.monotonic()
    result = run_step(
        _TEST_STEP,
        workspace=ws,
        env={"SHARD": "1", "PATH": f"{bindir}:/usr/bin:/bin"},
    )
    assert result.returncode == 0, result.stderr
    own = Path("/proc/self/stat").read_text().split()
    nice, pid, session = (int(x) for x in result.stdout.split()[:3])
    assert nice == min(int(own[18]) + 10, 19)
    assert session == pid
    assert session != int(own[5])
    assert time.monotonic() - started < 30


@pytest.mark.parametrize(
    ("has_records", "report_rc", "step_rc"),
    [(False, 1, 0), (True, 0, 0), (True, 1, 1)],
    ids=["no-records", "report-ok", "report-fails"],
)
def test_the_shard_report_runs_only_on_records(
    tmp_path: Path, has_records: bool, report_rc: int, step_rc: int
) -> None:
    # The report step writes no marker; it reports a shard's records when a
    # corpus cell left any, and a failing report fails the step.
    require_bash()
    files = {"edit-corpus-coverage/rec.json": "{}"} if has_records else {}
    files["edit-corpus-coverage/shard-1.done"] = ""
    ws = make_workspace(tmp_path, files=files)
    bindir = _stub_python(tmp_path, report_rc)
    result = run_step(
        _SHARD_REPORT,
        workspace=ws,
        env={
            "SHARD": "1",
            "LINUX_INTEGRATION_SHARDS": _SHARD_COUNT,
            "GITHUB_STEP_SUMMARY": str(ws / "_summary"),
            "PATH": f"{bindir}:/usr/bin:/bin",
        },
    )
    assert result.returncode == step_rc, result.stderr
    assert outside_is_intact(tmp_path)


@pytest.mark.parametrize(
    ("markers", "records", "rc", "message"),
    [
        # A cancelled shard: not judged, whatever was uploaded.
        ((), False, 0, f"only 0 of {_SHARD_COUNT} Linux shards finished"),
        (("1",), False, 0, f"only 1 of {_SHARD_COUNT} Linux shards finished"),
        (("2",), True, 0, f"only 1 of {_SHARD_COUNT} Linux shards finished"),
        (
            _ALL_SHARDS[:-1],
            True,
            0,
            f"only {len(_ALL_SHARDS) - 1} of {_SHARD_COUNT} Linux shards finished",
        ),
        # All finished and none recorded the PR tier: a real failure.
        (
            _ALL_SHARDS,
            False,
            1,
            "no Linux shard uploaded edit corpus coverage records",
        ),
        # All finished with records: the report decides (a stub that fails).
        (_ALL_SHARDS, True, 1, ""),
    ],
    ids=[
        "none-finished",
        "shard1-only",
        "shard2-only-with-records",
        "one-shard-missing",
        "all-no-records",
        "all-report-fails",
    ],
)
def test_the_floor_is_judged_only_when_every_shard_finished(
    tmp_path: Path,
    markers: tuple[str, ...],
    records: bool,
    rc: int,
    message: str,
) -> None:
    require_bash()
    files = {
        f"edit-corpus-coverage/edit-corpus-coverage-shard{m}/shard-{m}.done": ""
        for m in markers
    }
    if records:
        files["edit-corpus-coverage/edit-corpus-coverage-shard2/pr-abc.json"] = "{}"
    ws = make_workspace(tmp_path, files=files)
    bindir = _stub_python(tmp_path, 1)
    result = run_step(
        _FLOOR,
        workspace=ws,
        env={
            "LINUX_INTEGRATION_SHARDS": _SHARD_COUNT,
            "GITHUB_STEP_SUMMARY": str(ws / "_s"),
            "PATH": f"{bindir}:/usr/bin:/bin",
        },
    )
    assert result.returncode == rc, result.stdout + result.stderr
    assert message in result.stdout + result.stderr
    assert outside_is_intact(tmp_path)


def test_the_floor_requires_one_marker_from_each_shard(tmp_path: Path) -> None:
    files = {
        f"edit-corpus-coverage/edit-corpus-coverage-shard{n}/shard-1.done": ""
        for n in _ALL_SHARDS
    }
    files["edit-corpus-coverage/edit-corpus-coverage-shard1/pr-abc.json"] = "{}"
    ws = make_workspace(tmp_path, files=files)
    bindir = _stub_python(tmp_path, 1)
    result = run_step(
        _FLOOR,
        workspace=ws,
        env={
            "LINUX_INTEGRATION_SHARDS": _SHARD_COUNT,
            "GITHUB_STEP_SUMMARY": str(ws / "_s"),
            "PATH": f"{bindir}:/usr/bin:/bin",
        },
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"only 1 of {_SHARD_COUNT} Linux shards finished" in result.stdout


def test_the_floor_only_waits_for_linux_shards() -> None:
    jobs = _CONFIG["jobs"]
    dependency = jobs["edit-corpus-coverage"]["needs"]
    assert isinstance(dependency, str)
    matrix = jobs[dependency]["strategy"]["matrix"]["include"]
    assert all(entry["os"].startswith("ubuntu") for entry in matrix)
    assert len(matrix) == len(_ALL_SHARDS)
    assert {str(entry["shard"]) for entry in matrix} == set(_ALL_SHARDS)
    native = jobs["integration-native"]
    assert set(native["strategy"]["matrix"]["os"]) == {
        "macos-latest",
        "windows-latest",
    }
