# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Which default-branch snapshot a pull request's delta is measured against.

Plan: ``docs/contribute/plans/pr-delta-vs-main-snapshot.md``. Two decisions,
both pure functions over facts the Action's shell already fetched (git
parents/merge-bases, the artifacts and workflow-runs API documents), so every
rule is testable with no credentials -- the same split as
:mod:`~abicheck.frontends.action.baseline_source`:

1. :func:`select_base_commit` -- *which commit* the PR build sits on. The
   delta is only this PR's changes if the base is **exactly** the code the
   build was produced on top of; an older snapshot leaks other commits into
   the delta, a newer one hides changes. So the answer is an exact commit or
   a named refusal, never "the nearest one".
2. :func:`resolve_snapshot` -- *which stored snapshot* describes that commit,
   and, when none does, which of the distinct reasons applies. Every reason is
   its own :class:`DeltaOutcome`; none of them reads as "no changes"
   (ADR-065: absent is not removed).
"""

from __future__ import annotations

import enum
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .baseline_source import required_job_failures
from .run_selection import (
    RunExpectation,
    SourceRun,
    SourceRunRejected,
    verify_source_run,
)

__all__ = [
    "BaseSelection",
    "BUILDABLE_OUTCOMES",
    "COMMENT_ONLY_OUTCOMES",
    "delta_notes",
    "EQUIVALENCE_NOTE",
    "OPERAND_MATCH_NOTES",
    "DeltaOutcome",
    "SNAPSHOT_ARTIFACT_PREFIX",
    "SnapshotExpectation",
    "SnapshotResolution",
    "outcome_message",
    "resolve_snapshot",
    "select_base_commit",
    "select_stacked_base",
    "snapshot_artifact_name",
]

#: Every snapshot artifact is ``<prefix><full sha>[-<profile>]``.
SNAPSHOT_ARTIFACT_PREFIX = "abicheck-main-"

#: Events that may produce a default-branch snapshot. ``pull_request`` and
#: ``pull_request_target`` are deliberately absent (ADR-047 section 12): a
#: pull request must never be able to write what other PRs are measured
#: against.
SNAPSHOT_PRODUCER_EVENTS = ("push", "workflow_dispatch", "schedule")


class DeltaOutcome(enum.StrEnum):
    """One answer to "what is this PR's delta measured against?"."""

    RESOLVED = "resolved"
    #: Base not resolvable from the checkout: not a merge commit, or the
    #: history needed for it was not fetched.
    BASE_UNKNOWN = "base_unknown"
    BASE_AMBIGUOUS = "base_ambiguous"
    BASE_PENDING = "base_pending"
    BASE_FAILED = "base_failed"
    BASE_NOT_SNAPSHOTTED = "base_not_snapshotted"
    BASE_EXPIRED = "base_expired"
    #: A trusted run succeeded for the base, but no artifact is listed: it
    #: expired (the API no longer lists expired artifacts), was deleted, or
    #: was never uploaded. Which one is not knowable from the API.
    SNAPSHOT_MISSING = "snapshot_missing"
    UNTRUSTED_SOURCE = "untrusted_source"
    LOOKUP_FAILED = "lookup_failed"


_MESSAGES: dict[DeltaOutcome, str] = {
    DeltaOutcome.RESOLVED: "Changes in this {subject} (vs `{branch}@{sha7}`).",
    DeltaOutcome.BASE_UNKNOWN: (
        "Delta unavailable: the base commit could not be determined from this "
        "checkout. Check out the pull request merge commit with `fetch-depth: 2` "
        "(or `0` in head mode)."
    ),
    DeltaOutcome.BASE_AMBIGUOUS: (
        "Delta unavailable: this branch has several merge-bases with "
        "`{branch}`. Rebase onto or merge `{branch}`."
    ),
    DeltaOutcome.BASE_PENDING: (
        "Delta unavailable: the `{branch}@{sha7}` snapshot is still being "
        "built. Re-run this job when it finishes."
    ),
    DeltaOutcome.BASE_FAILED: (
        "Delta unavailable: the snapshot run for `{branch}@{sha7}` did not succeed."
    ),
    DeltaOutcome.BASE_NOT_SNAPSHOTTED: (
        "Delta unavailable: no snapshot was produced for `{branch}@{sha7}` "
        "(the snapshot workflow did not run for it, or the cache has no entry)."
    ),
    DeltaOutcome.BASE_EXPIRED: (
        "Delta unavailable: the `{branch}@{sha7}` snapshot expired. Push to this "
        "branch or use *Update branch* (a re-run reuses the old merge commit)."
    ),
    DeltaOutcome.SNAPSHOT_MISSING: (
        "Delta unavailable: the snapshot run for `{branch}@{sha7}` succeeded but "
        "no snapshot artifact is listed (expired, deleted, or never uploaded). "
        "Push to this branch or use *Update branch* to measure against a newer base."
    ),
    DeltaOutcome.UNTRUSTED_SOURCE: (
        "Delta unavailable: a snapshot for `{branch}@{sha7}` exists but was not "
        "produced by the configured snapshot workflow on `{branch}`."
    ),
    DeltaOutcome.LOOKUP_FAILED: (
        "Delta unavailable: the snapshot lookup failed (API error)."
    ),
}


#: ``resolved`` through the path-equivalent ancestor rule
#: (:mod:`.main_snapshot_ancestor`): the snapshot is of another commit than
#: the base, and the heading names both.
_RESOLVED_EQUIVALENT = (
    "Changes in this {subject} vs `{branch}@{snap7}` (equivalent to `{sha7}`)."
)

#: The second note of an equivalent-ancestor delta: what the substitution
#: rests on. The declared paths are the project's claim, not abicheck's.
EQUIVALENCE_NOTE = (
    "`{sha7}` has no snapshot; `{snap7}` is its nearest snapshotted first-parent "
    "ancestor, and no path declared in base-equivalent-paths differs between "
    "the two (a project claim abicheck does not verify)."
)


def outcome_message(
    outcome: DeltaOutcome,
    *,
    sha: str = "",
    branch: str = "main",
    subject: str = "PR",
    snapshot_sha: str = "",
) -> str:
    """The one-line comment/summary text for *outcome*.

    *snapshot_sha* names the commit whose snapshot was used when it is not
    *sha* itself (``base-equivalent-paths``); it changes only the
    ``resolved`` heading.
    """
    template = _MESSAGES[outcome]
    if outcome is DeltaOutcome.RESOLVED and snapshot_sha and snapshot_sha != sha:
        template = _RESOLVED_EQUIVALENT
    return template.format(
        sha7=sha[:7] or "?", branch=branch, subject=subject, snap7=snapshot_sha[:7]
    )


def snapshot_artifact_name(sha: str, profile: str = "") -> str:
    """The artifact name a snapshot of commit *sha* is stored under."""
    sha = sha.strip().lower()
    if len(sha) != 40 or any(ch not in "0123456789abcdef" for ch in sha):
        raise ValueError(f"not a full commit SHA: {sha!r}")
    suffix = f"-{profile}" if profile else ""
    if profile and not all(
        (ch.isascii() and ch.isalnum()) or ch in "._-" for ch in profile
    ):
        raise ValueError(f"profile {profile!r} has characters outside [A-Za-z0-9._-]")
    return f"{SNAPSHOT_ARTIFACT_PREFIX}{sha}{suffix}"


# ── 1. base commit ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class BaseSelection:
    outcome: DeltaOutcome
    sha: str = ""
    #: ``merge-commit`` | ``stack`` | ``head`` | ``merge-group`` -- what rule chose it.
    rule: str = ""
    message: str = ""

    @property
    def ok(self) -> bool:
        return self.outcome is DeltaOutcome.RESOLVED


def select_base_commit(
    mode: str,
    *,
    head_parents: Sequence[str] = (),
    merge_bases: Sequence[str] = (),
    merge_group_base: str = "",
) -> BaseSelection:
    """Choose the commit the PR build sits on.

    *mode*: ``merge-commit`` (the checkout is the PR merge commit -- base is
    its **first parent**, the base-branch tip GitHub merged onto), ``head``
    (the checkout is the PR head -- base is its unique merge-base with the
    default branch) or ``merge-group`` (base is the queue entry's
    ``base_sha``).

    *head_parents* is ``git rev-list --parents -n1 HEAD`` minus HEAD itself;
    *merge_bases* is ``git merge-base --all <default> HEAD``.
    """
    if mode == "merge-group":
        if merge_group_base:
            return BaseSelection(DeltaOutcome.RESOLVED, merge_group_base, mode)
        return BaseSelection(
            DeltaOutcome.BASE_UNKNOWN,
            rule=mode,
            message="the merge_group event has no base_sha",
        )
    if mode == "merge-commit":
        if len(head_parents) == 2:
            return BaseSelection(DeltaOutcome.RESOLVED, head_parents[0], mode)
        if not head_parents:
            reason = "the parent of HEAD is not in the local history (shallow checkout)"
        else:
            reason = (
                f"HEAD has {len(head_parents)} parent(s), so it is not a pull "
                "request merge commit -- use mode 'head' for a head checkout"
            )
        return BaseSelection(DeltaOutcome.BASE_UNKNOWN, rule=mode, message=reason)
    if mode == "head":
        unique = list(dict.fromkeys(merge_bases))
        if len(unique) == 1:
            return BaseSelection(DeltaOutcome.RESOLVED, unique[0], mode)
        if not unique:
            return BaseSelection(
                DeltaOutcome.BASE_UNKNOWN,
                rule=mode,
                message="no merge-base in the local history (fetch the default branch with full depth)",
            )
        return BaseSelection(
            DeltaOutcome.BASE_AMBIGUOUS,
            rule=mode,
            message=f"{len(unique)} merge-bases: {', '.join(b[:7] for b in unique)}",
        )
    raise ValueError(
        f"unknown base mode {mode!r}; expected merge-commit, head or merge-group"
    )


#: Compare-API statuses (``<branch>...<commit>``) of a commit on the branch.
_ON_BRANCH = frozenset({"identical", "behind"})


def select_stacked_base(chain: Sequence[tuple[str, str]], branch: str) -> BaseSelection:
    """The commit of *branch* that a stacked pull request's build sits on.

    GitHub builds each merge commit in a stack on the merge commit of the
    pull request below, so the checkout's first parent is a temporary commit
    on no branch and no workflow run ever names it. The base is the first
    commit of the first-parent *chain* that is on *branch*, the stack's
    target. *chain* pairs each commit, nearest first, with its compare-API
    status against *branch*. The comparison then covers this pull request
    and those below it.

    A merge-base with the branch tip is not equivalent: once a lower pull
    request lands, it is that pull request's own commit.
    """
    for sha, status in chain:
        if status in _ON_BRANCH:
            return BaseSelection(DeltaOutcome.RESOLVED, sha, "stack")
        if status not in ("ahead", "diverged"):
            return BaseSelection(
                DeltaOutcome.LOOKUP_FAILED,
                rule="stack",
                message=(
                    f"looking up the commit of `{branch}` below this stacked pull "
                    "request failed (GitHub API error, or a token without "
                    "`contents: read`)"
                ),
            )
    return BaseSelection(
        DeltaOutcome.BASE_UNKNOWN,
        rule="stack",
        message=(
            f"none of the {len(chain)} first parents of this stacked pull "
            f"request's merge commit is on `{branch}`"
        ),
    )


# ── 2. stored snapshot ──────────────────────────────────────────────────────


@dataclass(frozen=True)
class SnapshotExpectation:
    repository: str
    #: The snapshot workflow's file path or name.
    workflow: str
    #: The default branch the producer must have run on.
    branch: str
    base_sha: str
    artifact_name: str
    # Only ordinary build artifacts can come from the base branch's merge queue.
    allow_merge_group: bool = False


@dataclass(frozen=True)
class SnapshotResolution:
    outcome: DeltaOutcome
    artifact_id: str = ""
    run_id: str = ""
    message: str = ""
    rejected: tuple[str, ...] = field(default=())
    producer_run_id: str = ""

    @property
    def ok(self) -> bool:
        return self.outcome is DeltaOutcome.RESOLVED


def _runs_by_id(runs: Sequence[Any]) -> dict[str, tuple[Any, SourceRun]]:
    out: dict[str, tuple[Any, SourceRun]] = {}
    for raw in runs:
        try:
            run = SourceRun.from_api(raw)
        except SourceRunRejected:
            continue
        if run.run_id:
            out[run.run_id] = (raw, run)
    return out


def _producer_problem(run: SourceRun, expected: SnapshotExpectation) -> str:
    """Why *run* may not supply the snapshot, or ``""`` when it may."""
    try:
        verify_source_run(
            run,
            RunExpectation(
                repository=expected.repository,
                workflow=expected.workflow,
                allowed_conclusions=(),
            ),
        )
    except SourceRunRejected as exc:
        return f"{exc.code}: {exc.message}"
    if run.event == "merge_group" and expected.allow_merge_group:
        # Match the entire target, including slashes in release branch names.
        queue, _, entry = run.head_branch.rpartition("/")
        if not entry or queue != f"gh-readonly-queue/{expected.branch}":
            return f"branch-mismatch: {run.head_branch!r} is outside the queue for {expected.branch!r}"
    elif run.event not in SNAPSHOT_PRODUCER_EVENTS:
        return f"wrong-event: triggered by {run.event or '(unknown)'!r}"
    elif run.head_branch != expected.branch:
        return f"branch-mismatch: ran on {run.head_branch or '(none)'!r}, needed {expected.branch!r}"
    if run.head_sha != expected.base_sha:
        return f"head-sha-mismatch: built {run.head_sha or '(none)'}, needed {expected.base_sha}"
    return ""


_PUBLISHED, _PENDING, _FAILED = "published", "pending", "failed"


def _publication_state(
    run: SourceRun,
    *,
    accept_in_progress: bool,
    publisher_jobs: Sequence[str],
    publisher_step: str,
    jobs_by_run: Mapping[str, Any] | None,
) -> tuple[str, str]:
    """``(state, reason)``: may an artifact of trusted *run* be used yet?

    Without *publisher_jobs* the run's own conclusion decides: ``success``
    publishes; an unfinished run is pending (and publishes when
    *accept_in_progress*); any other conclusion failed.

    With *publisher_jobs* only those jobs' conclusions in the run's latest
    attempt decide, whatever the run concluded: the artifact API links an
    artifact to its **run** only (``workflow_run.id``, no attempt, no job),
    so "the jobs that upload the package all succeeded" is the strongest
    statement the evidence supports. Every named job ``success`` publishes;
    one that failed, or is absent from a finished run, failed; one not yet
    concluded, or absent from a running run (not started), is pending.
    A named *publisher_step* instead requires that step in each publisher job;
    a job still running is pending even when the run read earlier looked
    finished (the jobs list is read later, so a re-run's newer attempt wins).
    """
    in_progress = run.status != "completed" and not run.conclusion
    if not publisher_jobs:
        if run.conclusion == "success" or (accept_in_progress and in_progress):
            return _PUBLISHED, ""
        if in_progress and run.status:
            return _PENDING, "run concluded '(none yet)'"
        return _FAILED, f"run concluded {run.conclusion!r}"
    jobs = (jobs_by_run or {}).get(run.run_id)
    if jobs is None:
        return _FAILED, "jobs-unavailable: this run's job list was not supplied"
    failed, absent, unfinished = required_job_failures(
        jobs, publisher_jobs, step_name=publisher_step
    )
    if failed:
        if publisher_step:
            return (
                _FAILED,
                f"publisher step {publisher_step!r} did not succeed in: {', '.join(failed)}",
            )
        return _FAILED, f"publisher job(s) did not succeed: {', '.join(failed)}"
    if absent and not in_progress:
        return (
            _FAILED,
            f"publisher job(s) absent from the finished run: {', '.join(absent)}",
        )
    if absent or unfinished:
        return (
            _PENDING,
            f"publisher job(s) not finished: {', '.join(absent + unfinished)}",
        )
    return _PUBLISHED, ""


def resolve_snapshot(
    artifacts: Sequence[Any],
    runs: Sequence[Any],
    expected: SnapshotExpectation,
    *,
    lookup_failed: bool = False,
    accept_in_progress: bool = False,
    publisher_jobs: Sequence[str] = (),
    publisher_step: str = "",
    jobs_by_run: Mapping[str, Any] | None = None,
) -> SnapshotResolution:
    """Pick the snapshot artifact for ``expected.base_sha``.

    *artifacts* are ``GET .../actions/artifacts?name=<name>`` rows. *runs* are
    the snapshot workflow's runs at ``head_sha=<base>`` in **every** status,
    so a run still in progress can be told apart from one that never ran.

    An artifact is eligible only when its name matches exactly, it has not
    expired, and the run that uploaded it is one of *runs*, passes
    :func:`_producer_problem`, and has published (:func:`_publication_state`:
    conclusion ``success`` by default). Several eligible artifacts (a re-run
    of the snapshot workflow for the same commit) were all built from the
    base by the trusted workflow; the newest is taken and every other one is
    listed in ``rejected`` as superseded. Their archive digests cannot be
    compared instead: an artifact zip records upload timestamps, so two
    uploads of identical content never share one.

    *accept_in_progress* (``fetch-base-artifact``) also accepts an artifact
    uploaded by a trusted run that has not finished yet -- a build job that
    publishes its package before the test jobs run. A *completed* run must
    still have succeeded.

    *publisher_jobs* (``fetch-base-artifact``'s ``publisher-jobs``) replaces
    the run-level conclusion with the conclusions of the named jobs in the
    run's latest attempt, read from *jobs_by_run* (run id -> ``GET
    .../runs/{id}/jobs?filter=latest`` response): a package whose build job
    succeeded is used even when an unrelated test job of the same run
    failed, and is not used while that build job is still running. When
    *publisher_step* is given, each named job must have completed that step
    successfully, regardless of what happens in its subsequent steps.
    """
    if publisher_step and (not publisher_step.strip() or not publisher_jobs):
        raise ValueError("publisher_step needs a step name and publisher_jobs")
    if lookup_failed:
        return SnapshotResolution(
            DeltaOutcome.LOOKUP_FAILED, message="artifact or run lookup failed"
        )
    by_id = _runs_by_id(runs)

    def state(run: SourceRun) -> tuple[str, str]:
        return _publication_state(
            run,
            accept_in_progress=accept_in_progress,
            publisher_jobs=publisher_jobs,
            publisher_step=publisher_step,
            jobs_by_run=jobs_by_run,
        )

    rejected: list[str] = []
    eligible: list[Mapping[str, Any]] = []
    saw_expired = saw_untrusted = False
    for row in artifacts:
        if not isinstance(row, Mapping) or row.get("name") != expected.artifact_name:
            continue
        label = f"artifact {row.get('id', '?')}"
        run_ref = row.get("workflow_run")
        run_id = str(run_ref.get("id", "")) if isinstance(run_ref, Mapping) else ""
        entry = by_id.get(run_id)
        if entry is None:
            # The artifact API reports the producer's commit. A same-name
            # build of a *different* commit says nothing about the base: it
            # is recorded, but it is not evidence that an untrusted source
            # built the base (the runs list was filtered by the base SHA).
            # A matching or unreported SHA keeps the provenance refusal.
            built = (
                str(run_ref.get("head_sha") or "").lower()
                if isinstance(run_ref, Mapping)
                else ""
            )
            if built and built != expected.base_sha.lower():
                rejected.append(
                    f"{label}: other-commit: run {run_id or '?'} built {built[:7]}, not {expected.base_sha[:7]}"
                )
                continue
            saw_untrusted = True
            rejected.append(
                f"{label}: unknown-producer: run {run_id or '?'} is not a run of {expected.workflow} at {expected.base_sha[:7]}"
            )
            continue
        problem = _producer_problem(entry[1], expected)
        if problem:
            saw_untrusted = True
            rejected.append(f"{label}: {problem}")
            continue
        published, reason = state(entry[1])
        if published != _PUBLISHED:
            rejected.append(f"{label}: run {run_id}: {reason}")
            continue
        if row.get("expired"):
            saw_expired = True
            rejected.append(f"{label}: expired")
            continue
        eligible.append(row)

    if eligible:
        chosen = max(eligible, key=lambda row: int(row.get("id", 0) or 0))
        rejected.extend(
            f"artifact {row.get('id', '?')}: superseded by newer upload {chosen.get('id')}"
            for row in eligible
            if row is not chosen
        )
        run_ref = chosen.get("workflow_run")
        return SnapshotResolution(
            DeltaOutcome.RESOLVED,
            artifact_id=str(chosen.get("id", "")),
            run_id=str(run_ref.get("id", "")) if isinstance(run_ref, Mapping) else "",
            message=f"artifact {chosen.get('id')} from run {run_ref.get('id') if isinstance(run_ref, Mapping) else '?'}",
            rejected=tuple(rejected),
        )

    trusted = {
        run_id: state(run)[0]
        for run_id, (_raw, run) in by_id.items()
        if not _producer_problem(run, expected)
    }
    if _PENDING in trusted.values() or (
        not publisher_jobs
        and any(
            run.status and run.status != "completed"
            for _raw, run in by_id.values()
            if not _producer_problem(run, expected)
        )
    ):
        outcome = DeltaOutcome.BASE_PENDING
    elif saw_expired:
        outcome = DeltaOutcome.BASE_EXPIRED
    elif trusted and _PUBLISHED not in trusted.values():
        outcome = DeltaOutcome.BASE_FAILED
    elif trusted and not saw_untrusted:
        # A trusted run published for this exact commit, yet no artifact is
        # listed. Expired artifacts are no longer listed (2026-09), but a
        # deleted or never-uploaded one looks the same, so this is not
        # reported as `base_expired`.
        outcome = DeltaOutcome.SNAPSHOT_MISSING
    elif saw_untrusted:
        outcome = DeltaOutcome.UNTRUSTED_SOURCE
    else:
        outcome = DeltaOutcome.BASE_NOT_SNAPSHOTTED
    return SnapshotResolution(
        outcome,
        message=outcome.value,
        rejected=tuple(rejected),
        producer_run_id=max(
            (run_id for run_id in trusted if run_id.isdecimal()), key=int, default=""
        ),
    )


# ── the PR comment's notes ──────────────────────────────────────────────────

#: Lookup outcomes that ``delta-on-missing-base: build`` may answer by
#: building the base commit in the PR job: each one selected an exact base
#: commit. ``base_unknown`` and ``base_ambiguous`` selected none, so there is
#: nothing to build -- building "some" commit would fabricate a delta.
BUILDABLE_OUTCOMES = frozenset(
    {
        DeltaOutcome.BASE_PENDING,
        DeltaOutcome.BASE_FAILED,
        DeltaOutcome.BASE_NOT_SNAPSHOTTED,
        DeltaOutcome.BASE_EXPIRED,
        DeltaOutcome.SNAPSHOT_MISSING,
        DeltaOutcome.UNTRUSTED_SOURCE,
        DeltaOutcome.LOOKUP_FAILED,
    }
)

#: Decided by the main Action after the lookup, not by it: the snapshot
#: resolved but the comparison is not one a single-library delta can describe,
#: the delta rerun produced no report, or (``delta-on-missing-base: build``)
#: the base commit was built in this job -- or could not be.
COMMENT_ONLY_OUTCOMES = {
    "unsupported_operand": (
        "Delta unavailable: delta-baseline compares one library against one "
        "old library; this is a directory/package or audit-only comparison."
    ),
    "rerun_failed": (
        "Delta unavailable: the comparison against the default-branch snapshot "
        "produced no report."
    ),
    "base_built": (
        "Changes in this {subject} (vs `{branch}@{sha7}`, built in this job: "
        "no stored snapshot was available)."
    ),
    "base_build_failed": (
        "Delta unavailable: building `{branch}@{sha7}` in this job failed "
        "(checkout or delta-base-build-command; see the job log)."
    ),
    "base_dump_failed": (
        "Delta unavailable: `{branch}@{sha7}` was built in this job, but "
        "dumping it failed (see the job log)."
    ),
    # Operand identity (abicheck.workflows.delta_operand): the snapshot is not
    # shown to be the same library as this PR's. Never compared -- an
    # unrelated snapshot would read as every symbol removed (ADR-065).
    "operand_unmatched": (
        "Delta unavailable: the default-branch snapshot is of a different "
        "library than this PR's (no shared SONAME/install name, path or file "
        "name). If it was renamed, pair the two with `delta-operand-map`."
    ),
    "operand_ambiguous": (
        "Delta unavailable: the default-branch snapshot and this PR's library "
        "share a file name but their SONAME/install-name evidence disagrees, "
        "or `delta-operand-map` declares several targets for it. Declare one "
        "pairing with `delta-operand-map` if they are the same library."
    ),
    "operand_map_invalid": (
        "Delta unavailable: `delta-operand-map` is malformed (expected one "
        "`SNAPSHOT=PR` pair per line; the job log names the line)."
    ),
    "operand_unreadable": (
        "Delta unavailable: the identity of the default-branch snapshot or of "
        "this PR's library could not be read."
    ),
}

#: A matched pairing worth stating in the comment (the trivial ones -- same
#: loader name, same file name -- need no note). Keyed by
#: :class:`abicheck.workflows.delta_operand.MatchRule` values.
OPERAND_MATCH_NOTES = {
    "declared": (
        "The snapshot's library is paired with this PR's by `delta-operand-map`."
    ),
    "loader_name_version": (
        "The snapshot's library and this PR's differ only by SONAME/install-name "
        "version; the delta reports that version change."
    ),
    "file_name_version": (
        "The snapshot's library and this PR's differ only by file-name version."
    ),
}
#: The outcomes whose comment shows a delta (and so may carry a pairing note).
_MEASURED_OUTCOMES = {DeltaOutcome.RESOLVED.value, "base_built"}
_KNOWN_MATCH_RULES = {"", "loader_name", "file_name", *OPERAND_MATCH_NOTES}

_GATE_VERDICT = re.compile(r"^[A-Z][A-Z_]{0,39}$")
_FULL_SHA = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")


def delta_notes(
    outcome: str,
    *,
    base_sha: str = "",
    branch: str = "main",
    gate_verdict: str = "",
    merge_group: bool = False,
    operand_match: str = "",
    snapshot_sha: str = "",
) -> list[str]:
    """The quoted lines a delta-baseline comment carries.

    The outcome line, then -- for a ``resolved`` delta whose snapshot is of a
    path-equivalent ancestor (*snapshot_sha* other than *base_sha*) -- what
    that substitution rests on, then -- for a measured delta (``resolved`` or
    ``base_built``) whose operand pairing
    is not trivial (*operand_match*, a ``MatchRule`` value) -- how the
    snapshot's library was paired with this PR's, then the gate line.
    *snapshot_sha* is ignored for any other outcome: no stored snapshot was
    compared then.

    The one place their wording lives: the main Action's direct comment and
    the trusted fork publisher both call this, and the publisher calls it
    from *structured* fields of an analysis context a fork wrote -- never
    from text the fork chose. An unknown outcome is refused, not rendered.
    """
    subject = "merge-queue entry" if merge_group else "PR"
    if outcome in COMMENT_ONLY_OUTCOMES:
        first = COMMENT_ONLY_OUTCOMES[outcome].format(
            sha7=base_sha[:7] or "?", branch=branch or "main", subject=subject
        )
    else:
        try:
            parsed = DeltaOutcome(outcome)
        except ValueError as exc:
            raise ValueError(f"unknown delta outcome {outcome!r}") from exc
        first = outcome_message(
            parsed,
            sha=base_sha,
            branch=branch or "main",
            subject=subject,
            snapshot_sha=snapshot_sha if parsed is DeltaOutcome.RESOLVED else "",
        )
    if operand_match not in _KNOWN_MATCH_RULES:
        raise ValueError(f"unknown operand match rule {operand_match!r}")
    if snapshot_sha and not _FULL_SHA.match(snapshot_sha):
        raise ValueError(f"snapshot sha {snapshot_sha!r} is not a full commit SHA")
    if first.startswith("Delta unavailable"):
        first += " Showing the release-baseline comparison."
    lines = [first]
    if (
        outcome == DeltaOutcome.RESOLVED.value
        and snapshot_sha
        and snapshot_sha != base_sha
    ):
        lines.append(
            EQUIVALENCE_NOTE.format(sha7=base_sha[:7] or "?", snap7=snapshot_sha[:7])
        )
    if outcome in _MEASURED_OUTCOMES and operand_match in OPERAND_MATCH_NOTES:
        lines.append(OPERAND_MATCH_NOTES[operand_match])
    verdict = gate_verdict if _GATE_VERDICT.match(gate_verdict or "") else "unknown"
    gate = (
        f"Release gate: {verdict} (the comparison against the configured "
        "baseline); this check's status comes from the gate."
    )
    return [*lines, gate]
