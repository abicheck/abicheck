"""``actions/fetch-base-artifact``: an explicit ``base-sha`` and the
``publisher-jobs`` policy.

``base-sha`` serves events whose checkout has no PR merge commit (``push``
with one parent, ``workflow_dispatch``): the oracle is the commit the test
history built as the previous main tip, never the resolver's helpers.

``publisher-jobs`` judges the jobs that upload the package instead of the
whole run. The artifact API links an artifact to its run only
(``workflow_run`` carries ``id``, ``head_sha``, ``head_branch`` and
repository ids -- no attempt and no job), so the job conclusions are read
from the run's latest attempt (``jobs?filter=latest``), and every other
provenance check stays as strict as before.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from test_action_fetch_base_artifact import _art, _fetch, _producer, needs_git
from test_action_main_snapshot import _history, _Repo, _run

from abicheck.frontends.action.base_artifact import select_explicit_base
from abicheck.frontends.action.main_snapshot import (
    DeltaOutcome,
    SnapshotExpectation,
    resolve_snapshot,
)

_WF = ".github/workflows/build.yml"
_NAME = "svs-linux-x86_64"
_BUILD = "Build and unit tests (with static library)"
_TEST = "Integration tests (with static library)"


def _push_history(tmp_path: Path) -> tuple[_Repo, str, str]:
    """main: a -> b -> c, checked out at c (one parent): a push of c."""
    repo = _Repo(tmp_path / "repo")
    repo.commit("a")
    before = repo.commit("b")
    head = repo.commit("c")
    return repo, before, head


# ── 1. base-sha ─────────────────────────────────────────────────────────────


@needs_git
def test_push_with_one_parent_is_base_unknown_without_base_sha(tmp_path: Path) -> None:
    repo, _before, _head = _push_history(tmp_path)
    fields = _fetch(tmp_path, repo, "auto", [], [], event="push")
    assert fields["outcome"] == "base_unknown"
    assert fields["base-sha"] == ""
    assert "base-sha" in fields["message"]  # the remedy is named


@needs_git
@pytest.mark.parametrize("event", ["push", "workflow_dispatch"])
def test_base_sha_selects_exactly_that_commit(tmp_path: Path, event: str) -> None:
    repo, before, head = _push_history(tmp_path)
    # The same artifact name exists for the pushed commit itself and for the
    # one before it: only the named commit's build may be used.
    fields = _fetch(
        tmp_path,
        repo,
        "auto",
        [_art(9, 90), _art(8, 80)],
        [_producer(90, head), _producer(80, before)],
        event=event,
        base_sha=before,
    )
    assert fields["outcome"] == "resolved"
    assert fields["base-sha"] == before
    assert fields["run-id"] == "80"


@needs_git
def test_base_sha_without_a_build_is_not_replaced_by_the_branch_tip(
    tmp_path: Path,
) -> None:
    repo, before, head = _push_history(tmp_path)
    fields = _fetch(
        tmp_path,
        repo,
        "auto",
        [_art(9, 90)],
        [_producer(90, head)],
        event="push",
        base_sha=before,
    )
    assert fields["base-sha"] == before
    assert fields["outcome"] == "untrusted_source"  # head's build is refused
    assert "artifact-path" not in fields


@needs_git
@pytest.mark.parametrize(
    "bad",
    ["HEAD^", "main", "abc1234", "A" * 40, "g" * 40, "a" * 39, "a" * 41],
)
def test_malformed_base_sha_fails_the_step(tmp_path: Path, bad: str) -> None:
    repo, _before, _head = _push_history(tmp_path)
    out = _fetch(tmp_path, repo, "auto", [], [], base_sha=bad, expect_ok=False)
    assert "not a full commit SHA" in out["stdout"] + out["stderr"]
    assert "::error::" in out["stdout"]


@needs_git
def test_base_sha_with_a_non_auto_mode_fails_the_step(tmp_path: Path) -> None:
    repo, before, _head = _push_history(tmp_path)
    out = _fetch(
        tmp_path, repo, "merge-commit", [], [], base_sha=before, expect_ok=False
    )
    assert "leave mode at auto" in out["stdout"]


@needs_git
def test_all_zero_base_sha_is_base_unknown(tmp_path: Path) -> None:
    repo, _before, _head = _push_history(tmp_path)
    fields = _fetch(tmp_path, repo, "auto", [], [], event="push", base_sha="0" * 40)
    assert fields["outcome"] == "base_unknown"
    assert "created the branch" in fields["message"]


@needs_git
def test_pull_request_path_is_unchanged_without_base_sha(tmp_path: Path) -> None:
    repo, mode, base = _history(tmp_path, "old-branch-merge-commit")
    fields = _fetch(tmp_path, repo, "auto", [_art(7, 70)], [_producer(70, base)])
    assert (fields["outcome"], fields["base-sha"]) == ("resolved", base)


@pytest.mark.parametrize("sha", ["1" * 40, "f" * 64, f" {'2' * 40}\n"])
def test_select_explicit_base_accepts_full_shas(sha: str) -> None:
    selection = select_explicit_base(sha)
    assert selection.ok and selection.sha == sha.strip()
    assert selection.rule == "explicit"


# ── 2. publisher-jobs ───────────────────────────────────────────────────────

_BASE = "b" * 40
_UPLOAD = "Upload native package"


def _job(
    name: str, conclusion: str | None, status: str = "completed"
) -> dict[str, Any]:
    return {"name": name, "status": status, "conclusion": conclusion}


def _resolve(
    artifacts: list[Any],
    runs: list[Any],
    jobs: dict[str, list[Any]] | None,
    publisher: tuple[str, ...] = (_BUILD,),
    *,
    publisher_step: str = "",
) -> DeltaOutcome:
    return resolve_snapshot(
        artifacts,
        runs,
        SnapshotExpectation("o/r", _WF, "main", _BASE, _NAME),
        accept_in_progress=True,
        publisher_jobs=publisher,
        publisher_step=publisher_step,
        jobs_by_run={k: {"jobs": v} for k, v in (jobs or {}).items()},
    ).outcome


def _p(run_id: int, **kw: Any) -> dict[str, Any]:
    return _producer(run_id, _BASE, **kw)


@pytest.mark.parametrize(
    ("label", "run", "jobs", "outcome"),
    [
        (
            "build ok, other job failed",
            _p(70, conclusion="failure"),
            [_job(_BUILD, "success"), _job(_TEST, "failure")],
            DeltaOutcome.RESOLVED,
        ),
        (
            "build ok, other job cancelled",
            _p(70, conclusion="cancelled"),
            [_job(_BUILD, "success"), _job(_TEST, "cancelled")],
            DeltaOutcome.RESOLVED,
        ),
        (
            "build failed after uploading",
            _p(70, conclusion="failure"),
            [_job(_BUILD, "failure"), _job(_TEST, "skipped")],
            DeltaOutcome.BASE_FAILED,
        ),
        (
            "build skipped",
            _p(70, conclusion="success"),
            [_job(_BUILD, "skipped")],
            DeltaOutcome.BASE_FAILED,
        ),
        (
            "build absent from a finished run",
            _p(70, conclusion="failure"),
            [_job(_TEST, "failure")],
            DeltaOutcome.BASE_FAILED,
        ),
        (
            "run in progress, build still running",
            _p(70, status="in_progress", conclusion=""),
            [_job(_BUILD, None, "in_progress")],
            DeltaOutcome.BASE_PENDING,
        ),
        (
            "run in progress, build not started",
            _p(70, status="in_progress", conclusion=""),
            [],
            DeltaOutcome.BASE_PENDING,
        ),
        (
            "run in progress, build done",
            _p(70, status="in_progress", conclusion=""),
            [_job(_BUILD, "success"), _job(_TEST, None, "in_progress")],
            DeltaOutcome.RESOLVED,
        ),
        (
            # Re-run of failed jobs: the latest attempt lists the build job
            # carried over from attempt 1 and the re-run test job.
            "re-run, build carried over",
            {**_p(70, status="in_progress", conclusion=""), "run_attempt": 2},
            [_job(_BUILD, "success"), _job(_TEST, None, "queued")],
            DeltaOutcome.RESOLVED,
        ),
        (
            "re-run, build re-run and failed",
            {**_p(70, conclusion="failure"), "run_attempt": 2},
            [_job(_BUILD, "failure"), _job(_TEST, "skipped")],
            DeltaOutcome.BASE_FAILED,
        ),
        (
            "re-run, build re-running",
            {**_p(70, status="in_progress", conclusion=""), "run_attempt": 3},
            [_job(_BUILD, None, "in_progress")],
            DeltaOutcome.BASE_PENDING,
        ),
        (
            "jobs not supplied",
            _p(70, conclusion="failure"),
            None,
            DeltaOutcome.BASE_FAILED,
        ),
    ],
)
def test_publisher_jobs_decide(
    label: str, run: dict[str, Any], jobs: list[Any] | None, outcome: DeltaOutcome
) -> None:
    got = _resolve([_art(7, 70)], [run], None if jobs is None else {"70": jobs})
    assert got is outcome, label


def test_every_publisher_job_must_succeed() -> None:
    jobs = {"70": [_job(_BUILD, "success"), _job("Build (public only)", "failure")]}
    run = [_p(70, conclusion="failure")]
    both = (_BUILD, "Build (public only)")
    assert _resolve([_art(7, 70)], run, jobs, both) is DeltaOutcome.BASE_FAILED
    assert _resolve([_art(7, 70)], run, jobs, (_BUILD,)) is DeltaOutcome.RESOLVED


@pytest.mark.parametrize(
    ("label", "run", "outcome"),
    [
        ("other commit", _producer(70, "c" * 40), DeltaOutcome.UNTRUSTED_SOURCE),
        (
            "other workflow",
            _run(70, sha=_BASE, path=".github/workflows/x.yml"),
            DeltaOutcome.UNTRUSTED_SOURCE,
        ),
        ("other branch", _p(70, branch="feature"), DeltaOutcome.UNTRUSTED_SOURCE),
        ("pull_request", _p(70, event="pull_request"), DeltaOutcome.UNTRUSTED_SOURCE),
        ("fork", _p(70, repo="fork/r"), DeltaOutcome.UNTRUSTED_SOURCE),
    ],
)
def test_publisher_jobs_keep_provenance_checks(
    label: str, run: dict[str, Any], outcome: DeltaOutcome
) -> None:
    jobs = {"70": [_job(_BUILD, "success")]}
    assert _resolve([_art(7, 70)], [run], jobs) is outcome, label


def test_default_policy_still_needs_a_successful_run() -> None:
    jobs = {"70": [_job(_BUILD, "success"), _job(_TEST, "failure")]}
    run = [_p(70, conclusion="failure")]
    assert _resolve([_art(7, 70)], run, jobs, ()) is DeltaOutcome.BASE_FAILED


def _upload(
    conclusion: str | None, status: str = "completed", name: str = _UPLOAD
) -> dict[str, Any]:
    return {"name": name, "status": status, "conclusion": conclusion}


@pytest.mark.parametrize(
    ("job", "steps", "outcome"),
    [
        (_job(_BUILD, "failure"), [_upload("success")], DeltaOutcome.RESOLVED),
        (
            _job(_BUILD, None, "in_progress"),
            [_upload("success")],
            DeltaOutcome.RESOLVED,
        ),
        (_job(_BUILD, None, "in_progress"), [], DeltaOutcome.BASE_PENDING),
        (
            _job(_BUILD, None, "in_progress"),
            [_upload(None, "in_progress")],
            DeltaOutcome.BASE_PENDING,
        ),
        (_job(_BUILD, "failure"), [_upload("failure")], DeltaOutcome.BASE_FAILED),
        (_job(_BUILD, "failure"), [_upload("skipped")], DeltaOutcome.BASE_FAILED),
        (
            _job(_BUILD, "failure"),
            [_upload("success", name="Other upload")],
            DeltaOutcome.BASE_FAILED,
        ),
        (_job(_BUILD, "failure"), [_upload(None)], DeltaOutcome.BASE_FAILED),
        (_job(_BUILD, "failure"), [_upload(None, "queued")], DeltaOutcome.BASE_FAILED),
    ],
)
def test_publisher_step_decides(
    job: dict[str, Any], steps: list[Any], outcome: DeltaOutcome
) -> None:
    run = (
        _p(70, conclusion="failure")
        if job["status"] == "completed"
        else _p(70, status="in_progress", conclusion="")
    )
    jobs = {"70": [{**job, "steps": steps}]}
    assert _resolve([_art(7, 70)], [run], jobs, publisher_step=_UPLOAD) is outcome


def test_publisher_step_still_requires_the_exact_base() -> None:
    jobs = {"70": [{**_job(_BUILD, "failure"), "steps": [_upload("success")]}]}
    run = [_producer(70, "c" * 40, conclusion="failure")]
    assert (
        _resolve([_art(7, 70)], run, jobs, publisher_step=_UPLOAD)
        is DeltaOutcome.UNTRUSTED_SOURCE
    )


def test_publisher_step_must_succeed_in_every_matching_job() -> None:
    rows = [
        {**_job(_BUILD, "failure"), "steps": [_upload("success")]},
        {**_job(_BUILD, "failure"), "steps": [_upload("failure")]},
    ]
    run = [_p(70, conclusion="failure")]
    assert (
        _resolve([_art(7, 70)], run, {"70": rows}, publisher_step=_UPLOAD)
        is DeltaOutcome.BASE_FAILED
    )


@pytest.mark.parametrize("run_conclusion", ["failure", "success", "cancelled"])
def test_publisher_step_waits_for_a_running_job_of_a_rerun(run_conclusion: str) -> None:
    # The run list was read before a re-run started; the later jobs read
    # shows the newer attempt's job still running. The newer fact decides.
    rows = [{**_job(_BUILD, None, "in_progress"), "steps": []}]
    run = [_p(70, conclusion=run_conclusion)]
    assert (
        _resolve([_art(7, 70)], run, {"70": rows}, publisher_step=_UPLOAD)
        is DeltaOutcome.BASE_PENDING
    )


def test_publisher_step_requires_job_names_in_resolver() -> None:
    with pytest.raises(ValueError, match="publisher_jobs"):
        _resolve([_art(7, 70)], [_p(70)], {}, (), publisher_step=_UPLOAD)


@needs_git
@pytest.mark.parametrize(
    ("conclusion", "outcome"), [("success", "resolved"), ("failure", "base_failed")]
)
def test_run_sh_publisher_step_end_to_end(
    tmp_path: Path, conclusion: str, outcome: str
) -> None:
    repo, before, _head = _push_history(tmp_path)
    fields = _fetch(
        tmp_path,
        repo,
        "auto",
        [_art(8, 80)],
        [_producer(80, before, conclusion="failure")],
        event="push",
        base_sha=before,
        publisher_jobs=_BUILD,
        publisher_step=_UPLOAD,
        jobs={80: [{**_job(_BUILD, "failure"), "steps": [_upload(conclusion)]}]},
    )
    assert fields["outcome"] == outcome
    if outcome == "resolved":
        assert (
            Path(fields["artifact-path"]) / "svs-1.0.tar.gz"
        ).read_text() == "tarball"
    else:
        assert "artifact-path" not in fields
        assert "https://github.com/o/r/actions/runs/80" in fields["message"]


@needs_git
def test_run_sh_publisher_step_requires_jobs(tmp_path: Path) -> None:
    repo, before, _head = _push_history(tmp_path)
    fields = _fetch(
        tmp_path,
        repo,
        "auto",
        [],
        [],
        base_sha=before,
        publisher_step=_UPLOAD,
        expect_ok=False,
    )
    assert "publisher-step requires publisher-jobs" in fields["stdout"]


@needs_git
def test_run_sh_publisher_jobs_end_to_end(tmp_path: Path) -> None:
    repo, before, _head = _push_history(tmp_path)
    failed_run = [_producer(80, before, conclusion="failure")]
    jobs = {80: [_job(_BUILD, "success"), _job(_TEST, "failure")]}
    (tmp_path / "d").mkdir()
    (tmp_path / "p").mkdir()
    default = _fetch(
        tmp_path / "d",
        repo,
        "auto",
        [_art(8, 80)],
        failed_run,
        base_sha=before,
        jobs=jobs,
    )
    assert default["outcome"] == "base_failed"
    fields = _fetch(
        tmp_path / "p",
        repo,
        "auto",
        [_art(8, 80)],
        failed_run,
        event="push",
        base_sha=before,
        publisher_jobs=f"\n  {_BUILD}  \n",
        jobs=jobs,
    )
    assert (fields["outcome"], fields["run-id"]) == ("resolved", "80")
    assert (Path(fields["artifact-path"]) / "svs-1.0.tar.gz").read_text() == "tarball"


@needs_git
def test_run_sh_jobs_lookup_failure_is_lookup_failed(tmp_path: Path) -> None:
    repo, before, _head = _push_history(tmp_path)
    fields = _fetch(
        tmp_path,
        repo,
        "auto",
        [_art(8, 80)],
        [_producer(80, before, conclusion="failure")],
        base_sha=before,
        publisher_jobs=_BUILD,
        jobs={},  # the jobs endpoint answers 404
    )
    assert fields["outcome"] == "lookup_failed"


@pytest.mark.parametrize(
    "rows",
    [
        [_job(_BUILD, "failure"), _job(_BUILD, "success")],
        [_job(_BUILD, "success"), _job(_BUILD, "failure")],
        [_job(_BUILD, "success"), _job(_BUILD, "cancelled"), _job(_BUILD, "success")],
    ],
)
def test_a_failed_row_of_a_same_named_publisher_job_is_not_masked(
    rows: list[Any],
) -> None:
    """A matrix job with a constant ``name:`` lists one row per combination:
    any failed row fails publication, whatever order the API lists them."""
    run = [_p(70, conclusion="failure")]
    assert _resolve([_art(7, 70)], run, {"70": rows}) is DeltaOutcome.BASE_FAILED


def test_a_running_row_of_a_same_named_publisher_job_keeps_waiting() -> None:
    rows = [_job(_BUILD, "success"), _job(_BUILD, None, "in_progress")]
    run = [_p(70, status="in_progress", conclusion="")]
    assert _resolve([_art(7, 70)], run, {"70": rows}) is DeltaOutcome.BASE_PENDING


@needs_git
@pytest.mark.parametrize("publisher", ["", _BUILD])
def test_artifacts_are_listed_after_runs_and_jobs(
    tmp_path: Path, publisher: str
) -> None:
    """A job read as finished uploaded before the artifact list is read, so
    a stale list cannot end the wait early: every poll lists artifacts last."""
    repo, before, _head = _push_history(tmp_path)
    fields = _fetch(
        tmp_path,
        repo,
        "auto",
        [_art(8, 80)],
        [_producer(80, before)],
        base_sha=before,
        publisher_jobs=publisher,
        jobs={80: [_job(_BUILD, "success")]},
    )
    assert fields["outcome"] == "resolved"
    calls = [
        c
        for c in (tmp_path / "data" / "calls").read_text().splitlines()
        if "/zip" not in c
    ]
    kinds = [
        "artifacts"
        if "/actions/artifacts" in c
        else "jobs"
        if c.split()[3].endswith("/jobs")
        else "runs"
        for c in calls
    ]
    assert kinds == ["runs", *(["jobs"] if publisher else []), "artifacts"], calls


def _art_at(art_id: int, run_id: int, sha: str) -> dict[str, Any]:
    """An artifact row as the API lists it, with ``workflow_run.head_sha``."""
    row = _art(art_id, run_id)
    row["workflow_run"] = {"id": run_id, "head_sha": sha}
    return row


@needs_git
@pytest.mark.parametrize("publisher", ["", _BUILD])
def test_artifact_of_a_run_not_listed_yet_waits_then_resolves(
    tmp_path: Path, publisher: str
) -> None:
    """The producer starts between the runs and artifacts lookups: its upload
    names a run the runs list lacks. That is not an untrusted producer while
    the wait is open; the next poll sees the run and resolves."""
    repo, before, _head = _push_history(tmp_path)
    art = [_art_at(8, 80, before)]
    running = [_producer(80, before, status="in_progress", conclusion="")]
    fields = _fetch(
        tmp_path,
        repo,
        "auto",
        art,
        running,
        polls=[(art, [])],  # poll 0: artifact listed, run not yet
        wait=600,
        base_sha=before,
        publisher_jobs=publisher,
        jobs={80: [_job(_BUILD, "success"), _job(_TEST, None, "in_progress")]},
    )
    assert (fields["outcome"], fields["run-id"]) == ("resolved", "80")
    assert int((tmp_path / "data" / "polls").read_text()) == 2


@needs_git
def test_artifact_of_another_commit_never_makes_it_wait(tmp_path: Path) -> None:
    repo, before, head = _push_history(tmp_path)
    fields = _fetch(
        tmp_path,
        repo,
        "auto",
        [_art_at(9, 90, head)],  # a PR/other-commit build of the same name
        [],
        wait=600,
        base_sha=before,
    )
    # B's build says nothing about A: the workflow never ran for A.
    assert fields["outcome"] == "base_not_snapshotted"
    assert f"did not run for `main@{before[:7]}`" in fields["message"]
    assert int((tmp_path / "data" / "polls").read_text()) == 1


_OTHER = "c" * 40


def _outcome_without_jobs(artifacts: list[Any], runs: list[Any]) -> DeltaOutcome:
    return resolve_snapshot(
        artifacts,
        runs,
        SnapshotExpectation("o/r", _WF, "main", _BASE, _NAME),
        accept_in_progress=True,
    ).outcome


@pytest.mark.parametrize(
    ("artifacts", "runs", "expected"),
    [
        # no run for A; only another commit's build (sha case-insensitive)
        ([_art_at(9, 90, _OTHER)], [], DeltaOutcome.BASE_NOT_SNAPSHOTTED),
        ([_art_at(9, 90, _OTHER.upper())], [], DeltaOutcome.BASE_NOT_SNAPSHOTTED),
        (
            [_art_at(9, 90, _OTHER), _art_at(7, 70, "d" * 40)],
            [],
            DeltaOutcome.BASE_NOT_SNAPSHOTTED,
        ),
        # trusted run for A published, only B's archive listed
        ([_art_at(9, 90, _OTHER)], [_p(80)], DeltaOutcome.SNAPSHOT_MISSING),
        # A's sha from an unconfirmed run, or no head_sha at all: refused
        ([_art_at(9, 90, _BASE)], [], DeltaOutcome.UNTRUSTED_SOURCE),
        ([_art(9, 90)], [], DeltaOutcome.UNTRUSTED_SOURCE),
        ([_art_at(9, 90, _OTHER), _art(8, 85)], [], DeltaOutcome.UNTRUSTED_SOURCE),
    ],
)
def test_unlisted_producer_is_judged_by_its_commit(
    artifacts: list[Any], runs: list[Any], expected: DeltaOutcome
) -> None:
    assert _outcome_without_jobs(artifacts, runs) == expected


@pytest.mark.parametrize(
    ("artifacts", "runs", "expected"),
    [
        ([_art_at(8, 80, _BASE)], [], ["80"]),
        ([_art_at(8, 80, _BASE)], [_p(80)], []),
        ([_art_at(8, 80, "c" * 40)], [], []),  # other commit
        ([_art(8, 80)], [], []),  # no head_sha reported
        ([_art_at(8, 80, _BASE), _art_at(9, 80, _BASE)], [], ["80"]),
    ],
)
def test_unseen_producer_runs(
    artifacts: list[Any], runs: list[Any], expected: list[str]
) -> None:
    from abicheck.frontends.action.base_artifact import unseen_producer_runs

    assert unseen_producer_runs(artifacts, runs, _BASE) == expected
