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

"""The exact-base CI artifact a pull request's ABI check compares against.

``actions/fetch-base-artifact`` reuses ``fetch-main-snapshot``'s base-commit
rule (:func:`~.main_snapshot.select_base_commit`) and provenance checks
(:func:`~.main_snapshot.resolve_snapshot`) for an ordinary build artifact --
a release tarball the default-branch build already uploads under a fixed
name -- instead of a published ``snapshot.json``. This module owns what
differs: the artifact name's validation and the outcome wording, which
names the artifact and states every reason the base is unavailable.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from .main_snapshot import BaseSelection, DeltaOutcome

__all__ = [
    "DOWNLOAD_FAILED",
    "artifact_outcome_message",
    "select_explicit_base",
    "unseen_producer_runs",
    "validate_artifact_name",
]

_FULL_SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")

#: The artifact was found and trusted, but downloading or unpacking it
#: failed. Decided by the Action's shell after the lookup, so it is not a
#: :class:`DeltaOutcome` member (which the delta comment renders).
DOWNLOAD_FAILED = "download_failed"

_MESSAGES: dict[str, str] = {
    DeltaOutcome.RESOLVED: "Using artifact `{name}` built from `{branch}@{sha7}` (run {run}).",
    DeltaOutcome.BASE_UNKNOWN: (
        "Base artifact unavailable: the base commit could not be determined from "
        "this checkout. Check out the pull request merge commit with "
        "`fetch-depth: 2` (or `0` with mode: head), or pass `base-sha` "
        "(e.g. `github.event.before` on push)."
    ),
    DeltaOutcome.BASE_AMBIGUOUS: (
        "Base artifact unavailable: this branch has several merge-bases with "
        "`{branch}`. Rebase onto or merge `{branch}`."
    ),
    DeltaOutcome.BASE_PENDING: (
        "Base artifact unavailable: the `{workflow}` run for `{branch}@{sha7}` "
        "has not uploaded `{name}` yet (waiting for publication timed out)."
    ),
    DeltaOutcome.BASE_FAILED: (
        "Base artifact unavailable: the `{workflow}` run for `{branch}@{sha7}` "
        "did not successfully publish `{name}` under the configured requirements."
    ),
    DeltaOutcome.BASE_NOT_SNAPSHOTTED: (
        "Base artifact unavailable: `{workflow}` did not run for `{branch}@{sha7}`."
    ),
    DeltaOutcome.BASE_EXPIRED: (
        "Base artifact unavailable: `{name}` for `{branch}@{sha7}` has expired. "
        "Re-run `{workflow}` for that commit or update this branch."
    ),
    DeltaOutcome.SNAPSHOT_MISSING: (
        "Base artifact unavailable: the `{workflow}` run for `{branch}@{sha7}` "
        "lists no artifact `{name}` (expired, deleted, or never uploaded)."
    ),
    DeltaOutcome.UNTRUSTED_SOURCE: (
        "Base artifact unavailable: an artifact `{name}` for `{branch}@{sha7}` "
        "exists but was not uploaded by `{workflow}` on `{branch}` at that commit."
    ),
    DeltaOutcome.LOOKUP_FAILED: (
        "Base artifact unavailable: the artifact or run lookup failed (API error)."
    ),
    DOWNLOAD_FAILED: (
        "Base artifact unavailable: `{name}` from run {run} was found but "
        "downloading or unpacking it failed."
    ),
}


def artifact_outcome_message(
    outcome: str,
    *,
    name: str,
    workflow: str,
    sha: str = "",
    branch: str = "main",
    run: str = "",
) -> str:
    """The one-line summary for *outcome* (a :class:`DeltaOutcome` value or
    :data:`DOWNLOAD_FAILED`). An unknown outcome is refused."""
    try:
        template = _MESSAGES[outcome]
    except KeyError as exc:
        raise ValueError(f"unknown base-artifact outcome {outcome!r}") from exc
    return template.format(
        name=name, workflow=workflow, sha7=sha[:7] or "?", branch=branch, run=run or "?"
    )


def validate_artifact_name(name: str) -> str:
    """*name*, or :class:`ValueError` when it cannot be an exact artifact name.

    The lookup matches names exactly, so a wildcard or a path is a
    configuration error rather than a pattern.
    """
    if not name or name != name.strip():
        raise ValueError("artifact-name is empty or has surrounding whitespace")
    bad = set('"*?:<>|/\\\r\n') & set(name)
    if bad:
        raise ValueError(
            f"artifact-name {name!r} has characters an artifact name cannot hold: "
            + " ".join(sorted(repr(ch) for ch in bad))
        )
    return name


def select_explicit_base(sha: str) -> BaseSelection:
    """The base the caller named with the ``base-sha`` input.

    Used on events whose checkout has no PR merge commit (``push``,
    ``workflow_dispatch``): the workflow knows the base by its own rule
    (``github.event.before``, ``HEAD^``, the default branch's tip) and
    passes the exact commit. Only a full lowercase SHA-1 or SHA-256 hex
    name is accepted -- an abbreviation, a ref name or ``HEAD^`` is refused
    with :class:`ValueError` rather than resolved, because resolving a name
    here would be exactly the "nearby commit" substitution the exact-base
    rule forbids. The all-zero SHA (``github.event.before`` of a push that
    created the branch) names no commit and is ``base_unknown``.
    """
    value = sha.strip()
    if not _FULL_SHA.fullmatch(value):
        raise ValueError(
            f"base-sha {sha!r} is not a full commit SHA (40 or 64 lowercase hex "
            "characters); pass the exact commit, not a ref, an abbreviation or "
            "an expression such as HEAD^"
        )
    if not value.strip("0"):
        return BaseSelection(
            DeltaOutcome.BASE_UNKNOWN,
            rule="explicit",
            message="base-sha is the all-zero SHA (the push created the branch, so it has no previous commit)",
        )
    return BaseSelection(DeltaOutcome.RESOLVED, value, "explicit")


def unseen_producer_runs(
    artifacts: Sequence[Any], runs: Sequence[Any], base_sha: str
) -> list[str]:
    """Run ids that an artifact built from *base_sha* names but *runs* omits.

    The runs are read before the artifacts, so a producer that starts in
    between uploads an artifact whose run is not in the runs list yet. Such
    an artifact is not refused as an unknown producer while the wait is
    open: the caller polls again. An artifact of another commit (the
    ``workflow_run.head_sha`` the API reports) is never a reason to wait.
    """
    known = {
        str(row.get("id", ""))
        for row in runs
        if isinstance(row, Mapping) and row.get("id") is not None
    }
    unseen: dict[str, None] = {}  # ordered, deduplicated
    for row in artifacts:
        ref = row.get("workflow_run") if isinstance(row, Mapping) else None
        if not isinstance(ref, Mapping) or ref.get("head_sha") != base_sha:
            continue
        run_id = str(ref.get("id", "") or "")
        if run_id and run_id not in known:
            unseen[run_id] = None
    return list(unseen)
