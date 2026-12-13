"""In-process CLI tests for ``fetch-base-artifact``'s ``base-sha`` and
``publisher-jobs`` commands (``select-base --mode explicit``,
``resolve-base-artifact --publisher-job``, ``unseen-producer-runs``).

The end-to-end ``run.sh`` tests in ``test_action_fetch_base_artifact_policy``
exercise the same commands as subprocesses; these pin each command's exit
code, outputs and usage errors directly.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner
from test_action_fetch_base_artifact import _art, _producer

from abicheck.frontends.action import cli as _cli  # noqa: F401
from abicheck.frontends.action.cli_base import EXIT_REFUSED, action_cli

_BASE = "b" * 40
_NAME = "svs-linux-x86_64"
_BUILD = "Build"
_TEST = "Test"


def _outputs(path: Path) -> dict[str, str]:
    return dict(
        line.split("=", 1) for line in path.read_text().splitlines() if "=" in line
    )


def _art_at(art_id: int, run_id: int, sha: str) -> dict[str, Any]:
    row = _art(art_id, run_id, name=_NAME)
    row["workflow_run"] = {"id": run_id, "head_sha": sha}
    return row


def _write(path: Path, payload: Any) -> Path:
    path.write_text(json.dumps(payload))
    return path


# ── select-base --mode explicit ─────────────────────────────────────────────


@pytest.mark.parametrize(
    ("sha", "outcome", "base"),
    [(_BASE, "resolved", _BASE), ("0" * 40, "base_unknown", "")],
)
def test_select_base_explicit(
    tmp_path: Path, sha: str, outcome: str, base: str
) -> None:
    out = tmp_path / "out"
    result = CliRunner().invoke(
        action_cli,
        [
            "select-base",
            "--mode",
            "explicit",
            "--base-sha",
            sha,
            "--github-output",
            str(out),
        ],
    )
    assert result.exit_code == (0 if base else EXIT_REFUSED), result.output
    fields = _outputs(out)
    assert fields["outcome"] == outcome
    assert fields.get("base-sha", "") == base


@pytest.mark.parametrize(
    "argv",
    [
        ["--mode", "explicit"],  # explicit without a SHA
        ["--mode", "head", "--base-sha", _BASE],  # SHA with another mode
        ["--mode", "explicit", "--base-sha", "HEAD^"],
        ["--mode", "explicit", "--base-sha", _BASE[:12]],
    ],
)
def test_select_base_explicit_usage_errors(argv: list[str]) -> None:
    result = CliRunner().invoke(action_cli, ["select-base", *argv])
    assert result.exit_code == 2, result.output
    assert "base-sha" in result.output


# ── resolve-base-artifact --publisher-job ───────────────────────────────────


def _resolve(
    tmp_path: Path,
    run: dict[str, Any],
    jobs: list[dict[str, Any]] | None,
    *extra: str,
) -> tuple[int, dict[str, str], str]:
    artifacts = _write(tmp_path / "a.json", {"artifacts": [_art_at(7, 70, _BASE)]})
    runs = _write(tmp_path / "r.json", {"workflow_runs": [run]})
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir()
    if jobs is not None:
        _write(jobs_dir / "70.json", {"jobs": jobs})
    out = tmp_path / "out"
    result = CliRunner().invoke(
        action_cli,
        [
            "resolve-base-artifact", str(artifacts), str(runs),
            "--repository", "o/r",
            "--workflow", ".github/workflows/build.yml",
            "--branch", "main",
            "--base-sha", _BASE,
            "--artifact-name", _NAME,
            "--jobs-dir", str(jobs_dir),
            "--github-output", str(out),
            *extra,
        ],
    )  # fmt: skip
    return result.exit_code, _outputs(out) if out.exists() else {}, result.output


def _job(
    name: str, conclusion: str | None, status: str = "completed"
) -> dict[str, Any]:
    return {"name": name, "status": status, "conclusion": conclusion}


@pytest.mark.parametrize(
    ("run_conclusion", "jobs", "outcome"),
    [
        ("failure", [_job(_BUILD, "success"), _job(_TEST, "failure")], "resolved"),
        ("failure", [_job(_BUILD, "failure")], "base_failed"),
        ("success", None, "base_failed"),  # jobs not supplied
    ],
)
def test_resolve_with_publisher_job(
    tmp_path: Path, run_conclusion: str, jobs: list[Any] | None, outcome: str
) -> None:
    run = _producer(70, _BASE, conclusion=run_conclusion)
    code, fields, output = _resolve(tmp_path, run, jobs, "--publisher-job", _BUILD)
    assert fields.get("outcome") == outcome, output
    assert code == (0 if outcome == "resolved" else EXIT_REFUSED), output


def test_resolve_rejects_whitespace_only_publisher_step(tmp_path: Path) -> None:
    code, fields, output = _resolve(
        tmp_path,
        _producer(70, _BASE),
        [_job(_BUILD, "success")],
        "--publisher-job",
        _BUILD,
        "--publisher-step",
        "  ",
    )
    assert code == 2
    assert not fields
    assert "nonblank step name" in output


def test_unreadable_jobs_file_is_skipped(tmp_path: Path) -> None:
    jobs_dir = tmp_path / "pre"
    jobs_dir.mkdir()
    (jobs_dir / "70.json").write_text("{not json")
    artifacts = _write(tmp_path / "a.json", {"artifacts": [_art_at(7, 70, _BASE)]})
    runs = _write(tmp_path / "r.json", {"workflow_runs": [_producer(70, _BASE)]})
    out = tmp_path / "out"
    result = CliRunner().invoke(
        action_cli,
        [
            "resolve-base-artifact", str(artifacts), str(runs),
            "--repository", "o/r", "--workflow", ".github/workflows/build.yml",
            "--branch", "main", "--base-sha", _BASE, "--artifact-name", _NAME,
            "--publisher-job", _BUILD, "--jobs-dir", str(jobs_dir),
            "--github-output", str(out),
        ],
    )  # fmt: skip
    assert result.exit_code == EXIT_REFUSED, result.output
    assert _outputs(out)["outcome"] == "base_failed"


def test_default_policy_ignores_jobs(tmp_path: Path) -> None:
    run = _producer(70, _BASE, conclusion="success")
    code, fields, output = _resolve(tmp_path, run, [_job(_BUILD, "failure")])
    assert (code, fields.get("outcome")) == (0, "resolved"), output


def test_publisher_job_needs_jobs_dir(tmp_path: Path) -> None:
    artifacts = _write(tmp_path / "a.json", {"artifacts": []})
    runs = _write(tmp_path / "r.json", {"workflow_runs": []})
    result = CliRunner().invoke(
        action_cli,
        [
            "resolve-base-artifact", str(artifacts), str(runs),
            "--repository", "o/r", "--workflow", "w", "--branch", "main",
            "--base-sha", _BASE, "--artifact-name", _NAME,
            "--publisher-job", _BUILD,
        ],
    )  # fmt: skip
    assert result.exit_code == 2
    assert "--jobs-dir" in result.output


# ── unseen-producer-runs ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("artifacts", "runs", "code", "printed"),
    [
        (
            [_art_at(7, 71, _BASE), _art_at(8, 71, _BASE)],
            [_producer(70, _BASE)],
            0,
            ["71"],
        ),
        ([_art_at(7, 70, _BASE)], [_producer(70, _BASE)], EXIT_REFUSED, []),
        ([_art_at(7, 71, "c" * 40)], [], EXIT_REFUSED, []),
    ],
)
def test_unseen_producer_runs_cmd(
    tmp_path: Path, artifacts: list[Any], runs: list[Any], code: int, printed: list[str]
) -> None:
    a = _write(tmp_path / "a.json", {"artifacts": artifacts})
    r = _write(tmp_path / "r.json", {"workflow_runs": runs})
    result = CliRunner().invoke(
        action_cli, ["unseen-producer-runs", str(a), str(r), "--base-sha", _BASE]
    )
    assert result.exit_code == code, result.output
    assert result.output.split() == printed
