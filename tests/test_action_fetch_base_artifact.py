"""``actions/fetch-base-artifact``: the exact base build's CI artifact.

The Action's own ``run.sh`` runs against real git histories (the same five
checkout scenarios ``fetch-main-snapshot`` is held to) and a ``gh`` stub
answering the Actions API. The oracle is the constructed history -- the
commit the scenario built as the base -- and the provenance of each stub
row, never the resolver's own helpers.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest
from _workflow_exec import bash_executable, require_bash
from click.testing import CliRunner
from test_action_main_snapshot import _SCENARIOS, _history, _Repo, _run

from abicheck.frontends.action.base_artifact import (
    DOWNLOAD_FAILED,
    artifact_outcome_message,
    validate_artifact_name,
)
from abicheck.frontends.action.cli import action_cli
from abicheck.frontends.action.main_snapshot import DeltaOutcome

_ROOT = Path(__file__).resolve().parent.parent
_SH = _ROOT / "actions" / "fetch-base-artifact" / "run.sh"
_WF = ".github/workflows/build.yml"
_NAME = "svs-linux-x86_64"
_QUEUE = "gh-readonly-queue/main/pr-42-abcdef"

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


def _art(
    art_id: int, run_id: int, *, name: str = _NAME, expired: bool = False
) -> dict[str, Any]:
    return {
        "id": art_id,
        "name": name,
        "expired": expired,
        "workflow_run": {"id": run_id},
    }


def _producer(run_id: int, sha: str, **kw: Any) -> dict[str, Any]:
    return _run(run_id, sha=sha, path=_WF, **kw)


def _stub(bin_dir: Path, data: Path) -> None:
    """``gh`` answering from *data*: ``<n>.artifacts.json`` per poll if
    present (else ``artifacts.json``), ``runs.json``, ``artifact.zip``; a
    ``fail-lookup`` file makes every lookup fail."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    stub = bin_dir / "gh"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        f'D="{data}"\n'
        'echo "$*" >> "$D/calls"\n'
        '[[ -e "$D/fail-lookup" ]] && { echo "HTTP 502" >&2; exit 1; }\n'
        'for a in "$@"; do case "$a" in\n'
        '  */actions/artifacts/*/zip) [[ -f "$D/artifact.zip" ]] || { echo "HTTP 410" >&2; exit 1; }; cat "$D/artifact.zip"; exit 0 ;;\n'
        '  */actions/artifacts) n=$(cat "$D/polls" 2>/dev/null || echo 0); echo $((n+1)) > "$D/polls";\n'
        '     if [[ -f "$D/$n.artifacts.json" ]]; then cat "$D/$n.artifacts.json"; else cat "$D/artifacts.json"; fi; exit 0 ;;\n'
        '  */compare/*|*/commits/*) exec bash "$STACK_API" "$a" ;;\n'
        '  */runs/*/jobs) id=${a%/jobs}; id=${id##*/}; [[ -f "$D/jobs-$id.json" ]] || { echo "HTTP 404" >&2; exit 1; }; cat "$D/jobs-$id.json"; exit 0 ;;\n'
        '  */runs) n=$(cat "$D/polls" 2>/dev/null || echo 0);\n'
        '     if [[ -f "$D/$n.runs.json" ]]; then cat "$D/$n.runs.json"; else cat "$D/runs.json"; fi; exit 0 ;;\n'
        "esac; done\n"
        'echo "unexpected: $*" >&2; exit 1\n',
        encoding="utf-8",
    )
    stub.chmod(0o755)


def _fetch(
    tmp_path: Path,
    repo: _Repo,
    mode: str,
    artifacts: list[Any],
    runs: list[Any],
    *,
    download: bool = True,
    fail_lookup: bool = False,
    polls: list[tuple[list[Any], list[Any]]] = (),  # type: ignore[assignment]
    wait: int = 0,
    event: str = "pull_request",
    base_sha: str = "",
    publisher_jobs: str = "",
    publisher_step: str = "",
    jobs: dict[int, list[Any]] | None = None,
    expect_ok: bool = True,
) -> dict[str, str]:
    require_bash()
    data = tmp_path / "data"
    data.mkdir()
    (data / "artifacts.json").write_text(json.dumps(artifacts))
    (data / "runs.json").write_text(json.dumps(runs))
    for i, (arts, rns) in enumerate(polls):
        (data / f"{i}.artifacts.json").write_text(json.dumps(arts))
        (data / f"{i}.runs.json").write_text(json.dumps(rns))
    if fail_lookup:
        (data / "fail-lookup").write_text("")
    for run_id, rows in (jobs or {}).items():
        (data / f"jobs-{run_id}.json").write_text(json.dumps(rows))
    if download:
        with zipfile.ZipFile(data / "artifact.zip", "w") as zf:
            zf.writestr("svs-1.0.tar.gz", "tarball")
    _stub(tmp_path / "bin", data)
    out = tmp_path / "gh_output"
    out.write_text("")
    env = {k: v for k, v in os.environ.items() if not k.startswith("INPUT_")}
    env.update(
        {
            "PATH": os.pathsep.join(
                [str(tmp_path / "bin"), str(Path(sys.executable).parent), env["PATH"]]
            ),
            "GITHUB_OUTPUT": str(out),
            "REPO": "o/r",
            "EVENT_NAME": event,
            "INPUT_BASE_SHA": base_sha,
            "INPUT_PUBLISHER_JOBS": publisher_jobs,
            "INPUT_PUBLISHER_STEP": publisher_step,
            "INPUT_WORKFLOW": _WF,
            "INPUT_ARTIFACT_NAME": _NAME,
            "INPUT_MODE": mode,
            "INPUT_BRANCH": "main",
            "INPUT_WAIT_TIMEOUT": str(wait),
            "INPUT_DESTINATION": str(tmp_path / "dest"),
            "ABICHECK_POLL_SECONDS": "0",
        }
    )
    result = subprocess.run(
        [bash_executable(), str(_SH)],
        cwd=repo.path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if not expect_ok:
        assert result.returncode != 0, result.stdout
        return {"stdout": result.stdout, "stderr": result.stderr}
    assert result.returncode == 0, result.stderr
    fields: dict[str, str] = {}
    for line in out.read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        fields[key] = value  # last write wins, as in GitHub
    return fields


@needs_git
@pytest.mark.parametrize("scenario", _SCENARIOS)
def test_downloads_the_artifact_built_from_the_constructed_base(
    tmp_path: Path, scenario: str
) -> None:
    repo, mode, base = _history(tmp_path, scenario)
    other = repo.git("rev-parse", "HEAD")  # the PR build itself, never the base
    assert other != base
    # The same artifact name is uploaded for every commit: only the row whose
    # producer built *base* may be taken, whatever order the API lists them.
    fields = _fetch(
        tmp_path,
        repo,
        mode,
        [_art(8, 80), _art(7, 70)],
        [_producer(80, other), _producer(70, base)],
    )
    assert fields["outcome"] == "resolved"
    assert fields["base-sha"] == base
    assert fields["run-id"] == "70"
    assert (Path(fields["artifact-path"]) / "svs-1.0.tar.gz").read_text() == "tarball"


@needs_git
@pytest.mark.parametrize(
    ("event", "branch", "same_commit"),
    [
        ("merge_group", "main", True),
        ("merge_group", "gh-readonly-queue/main/", True),
        ("merge_group", "gh-readonly-queue/main/other/pr-42-abcdef", True),
        ("merge_group", "gh-readonly-queue/main-next/pr-42-abcdef", True),
        ("merge_group", _QUEUE, False),
        ("push", _QUEUE, True),
        ("pull_request", _QUEUE, True),
    ],
)
def test_rejects_mismatched_queue_producer(
    tmp_path: Path, event: str, branch: str, same_commit: bool
) -> None:
    repo, mode, base = _history(tmp_path, "old-branch-merge-commit")
    sha = base if same_commit else repo.git("rev-parse", "HEAD")
    runs = [_producer(70, sha, event=event, branch=branch)]
    fields = _fetch(tmp_path, repo, mode, [_art(7, 70)], runs)
    assert fields["outcome"] == "untrusted_source"
    assert "artifact-path" not in fields
    assert "/artifacts/7/zip" not in (tmp_path / "data/calls").read_text()


def _one(
    tmp_path: Path, artifacts: list[Any], runs_for: Any, **kw: Any
) -> dict[str, str]:
    repo, mode, base = _history(tmp_path, "old-branch-merge-commit")
    fields = _fetch(tmp_path, repo, mode, artifacts, runs_for(base), **kw)
    assert fields["base-sha"] == base
    return fields


@needs_git
@pytest.mark.parametrize(
    ("label", "artifacts", "runs_for", "outcome"),
    [
        (
            "merge queue built this base",
            [_art(7, 70)],
            lambda b: [_producer(70, b, event="merge_group", branch=_QUEUE)],
            "resolved",
        ),
        (
            "merge queue still building this base",
            [],
            lambda b: [
                _producer(
                    70,
                    b,
                    event="merge_group",
                    branch=_QUEUE,
                    status="in_progress",
                    conclusion="",
                )
            ],
            "base_pending",
        ),
        # Uploaded by the build job; the producer's test jobs still run.
        (
            "in progress, uploaded",
            [_art(7, 70)],
            lambda b: [_producer(70, b, status="in_progress", conclusion="")],
            "resolved",
        ),
        (
            "queued, not uploaded",
            [],
            lambda b: [_producer(70, b, status="queued", conclusion="")],
            "base_pending",
        ),
        (
            "in progress, not uploaded",
            [],
            lambda b: [_producer(70, b, status="in_progress", conclusion="")],
            "base_pending",
        ),
        (
            "finished but failed",
            [_art(7, 70)],
            lambda b: [_producer(70, b, conclusion="failure")],
            "base_failed",
        ),
        ("producer never ran", [], lambda b: [], "base_not_snapshotted"),
        (
            "succeeded, no such artifact",
            [],
            lambda b: [_producer(70, b)],
            "snapshot_missing",
        ),
        (
            "expired",
            [_art(7, 70, expired=True)],
            lambda b: [_producer(70, b)],
            "base_expired",
        ),
        (
            "other repository",
            [_art(7, 70)],
            lambda b: [_producer(70, b, repo="fork/r")],
            "untrusted_source",
        ),
        (
            "other branch",
            [_art(7, 70)],
            lambda b: [_producer(70, b, branch="feature")],
            "untrusted_source",
        ),
        (
            "other workflow",
            [_art(7, 70)],
            lambda b: [_run(70, sha=b, path=".github/workflows/evil.yml")],
            "untrusted_source",
        ),
        (
            "pull_request event",
            [_art(7, 70)],
            lambda b: [_producer(70, b, event="pull_request")],
            "untrusted_source",
        ),
        (
            "same name, other commit",
            [_art(7, 70)],
            lambda b: [_producer(70, "c" * 40)],
            "untrusted_source",
        ),
    ],
)
def test_outcomes(
    tmp_path: Path, label: str, artifacts: list[Any], runs_for: Any, outcome: str
) -> None:
    fields = _one(tmp_path, artifacts, runs_for)
    assert fields["outcome"] == outcome, label
    if outcome == "resolved":
        assert fields["run-id"] == "70"
        assert Path(fields["artifact-path"]).is_dir()
    else:
        assert "artifact-path" not in fields
        assert fields["message"].startswith("Base artifact unavailable:"), fields[
            "message"
        ]


@needs_git
def test_waits_for_publication_then_resolves(tmp_path: Path) -> None:
    repo, mode, base = _history(tmp_path, "old-branch-merge-commit")
    running = [_producer(70, base, status="in_progress", conclusion="")]
    fields = _fetch(
        tmp_path,
        repo,
        mode,
        [_art(7, 70)],
        running,
        polls=[([], running), ([], running)],
        wait=600,
    )
    assert fields["outcome"] == "resolved"
    assert int((tmp_path / "data" / "polls").read_text()) == 3


@needs_git
def test_lookup_and_download_failures_are_named_not_absent(tmp_path: Path) -> None:
    fields = _one(
        tmp_path / "l", [_art(7, 70)], lambda b: [_producer(70, b)], fail_lookup=True
    )
    assert fields["outcome"] == "lookup_failed"
    fields = _one(
        tmp_path / "d", [_art(7, 70)], lambda b: [_producer(70, b)], download=False
    )
    assert fields["outcome"] == DOWNLOAD_FAILED
    assert fields["run-id"] == "70"
    assert "downloading or unpacking it failed" in fields["message"]
    assert "artifact-path" not in fields


@needs_git
def test_base_unknown_states_the_reason(tmp_path: Path) -> None:
    repo, _mode, _base = _history(tmp_path, "old-branch-head")
    fields = _fetch(tmp_path, repo, "merge-commit", [], [])  # head is no merge commit
    assert fields["outcome"] == "base_unknown"
    assert fields["base-sha"] == ""
    assert "not a pull request merge commit" in fields["message"]


@pytest.mark.parametrize("outcome", [*(o.value for o in DeltaOutcome), DOWNLOAD_FAILED])
def test_every_outcome_has_a_message(outcome: str) -> None:
    msg = artifact_outcome_message(
        outcome, name=_NAME, workflow="build.yml", sha="a" * 40, run="5"
    )
    expected = (
        "Using artifact" if outcome == "resolved" else "Base artifact unavailable:"
    )
    assert msg.startswith(expected)
    assert "{" not in msg


def test_unknown_outcome_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown base-artifact outcome"):
        artifact_outcome_message("clean", name=_NAME, workflow="w")


@pytest.mark.parametrize("bad", ["", " x", "svs-*", "a/b", "a\\b", "x?"])
def test_artifact_name_must_be_exact(bad: str) -> None:
    with pytest.raises(ValueError):
        validate_artifact_name(bad)
    result = CliRunner().invoke(
        action_cli,
        [
            "resolve-base-artifact",
            __file__,
            __file__,
            "--repository",
            "o/r",
            "--workflow",
            _WF,
            "--branch",
            "main",
            "--base-sha",
            "a" * 40,
            "--artifact-name",
            bad,
        ],
    )
    assert result.exit_code == 2


# ── in-process: the resolver and the CLI commands ──────────────────────────

_BASE = "b" * 40


def _cli(
    tmp_path: Path, artifacts: list[Any], runs: list[Any]
) -> tuple[int, dict[str, str]]:
    a, r, out = tmp_path / "a.json", tmp_path / "r.json", tmp_path / "out"
    a.write_text(json.dumps(artifacts))
    r.write_text(json.dumps({"workflow_runs": runs}))
    result = CliRunner().invoke(
        action_cli,
        [
            "resolve-base-artifact",
            str(a),
            str(r),
            "--repository",
            "o/r",
            "--workflow",
            _WF,
            "--branch",
            "main",
            "--base-sha",
            _BASE,
            "--artifact-name",
            _NAME,
            "--github-output",
            str(out),
        ],
    )
    fields = dict(line.partition("=")[::2] for line in out.read_text().splitlines())
    return result.exit_code, fields


@pytest.mark.parametrize(
    ("status", "conclusion", "exit_code", "outcome"),
    [
        ("completed", "success", 0, "resolved"),
        ("in_progress", "", 0, "resolved"),  # uploaded before the tests finish
        ("completed", "failure", 3, "base_failed"),
        ("completed", "cancelled", 3, "base_failed"),
    ],
)
def test_cli_resolve_base_artifact(
    tmp_path: Path, status: str, conclusion: str, exit_code: int, outcome: str
) -> None:
    code, fields = _cli(
        tmp_path,
        [_art(7, 70)],
        [_producer(70, _BASE, status=status, conclusion=conclusion)],
    )
    assert (code, fields["outcome"]) == (exit_code, outcome)
    if outcome == "resolved":
        assert (fields["artifact-id"], fields["run-id"]) == ("7", "70")
        assert fields["message"].startswith(
            f"Using artifact `{_NAME}` built from `main@bbbbbbb`"
        )
    else:
        assert fields["artifact-id"] == ""


def test_snapshot_lookup_still_needs_a_finished_run(tmp_path: Path) -> None:
    """accept_in_progress is the base-artifact rule only: fetch-main-snapshot's
    resolver keeps refusing an in-progress run's upload."""
    from abicheck.frontends.action.main_snapshot import (
        SnapshotExpectation,
        resolve_snapshot,
    )

    expected = SnapshotExpectation("o/r", _WF, "main", _BASE, _NAME)
    rows = [_art(7, 70)]
    runs = [_producer(70, _BASE, status="in_progress", conclusion="")]
    assert resolve_snapshot(rows, runs, expected).outcome is DeltaOutcome.BASE_PENDING
    assert (
        resolve_snapshot(rows, runs, expected, accept_in_progress=True).outcome
        is DeltaOutcome.RESOLVED
    )


@pytest.mark.parametrize("outcome", ["download_failed", "base_pending"])
def test_cli_base_artifact_message(outcome: str) -> None:
    result = CliRunner().invoke(
        action_cli,
        [
            "base-artifact-message",
            "--outcome",
            outcome,
            "--artifact-name",
            _NAME,
            "--workflow",
            _WF,
            "--base-sha",
            _BASE,
            "--run-id",
            "70",
        ],
    )
    assert result.exit_code == 0
    assert result.output.startswith("Base artifact unavailable:")
    assert "build.yml" in result.output or "run 70" in result.output


def test_cli_base_artifact_message_refuses_unknown() -> None:
    result = CliRunner().invoke(
        action_cli,
        [
            "base-artifact-message",
            "--outcome",
            "clean",
            "--artifact-name",
            _NAME,
            "--workflow",
            _WF,
        ],
    )
    assert result.exit_code == 2
