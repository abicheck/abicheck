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
"""What ``compare --no-baseline DIR`` can say about its members *together*.

Each member's own audit sees one library. Two facts exist only between them:
two libraries compete to define one symbol, and a release does not keep a
promise of its instantiation manifest. Both are properties of the candidate
alone, so an audit can state them without a baseline (ADR-068 D2).

The detectors are the ones :func:`abicheck.bundle.compare_bundle` runs; a
comparison reports only what the release adds, an audit reports what is there.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..bundle_manifest import InstantiationManifest
    from ..model.change import Change
    from .no_baseline_set import NoBaselineSetPlan, NoBaselineSetResult

__all__ = ["SetBundleAudit", "audit_set_bundle", "resolve_set_manifest"]


@dataclass(frozen=True)
class SetBundleAudit:
    """The findings between the members of one audited set."""

    findings: tuple[Change, ...] = ()
    #: Manifest promises that could not be checked, and why.
    notes: tuple[str, ...] = ()


def resolve_set_manifest(
    plan: NoBaselineSetPlan | None,
    manifest_path: Path | None,
    *,
    variant: str | None = None,
) -> InstantiationManifest | None:
    """The manifest the audit enforces: *manifest_path*, or else the one a
    stored package embeds -- the rule a two-sided release comparison uses.

    With no *plan* (a dry run extracts nothing) only *manifest_path* is read.
    Raises :class:`~abicheck.errors.ReleaseOperandContentError` for a file
    that cannot be read as a manifest.
    """
    from .release_bundle import resolve_bundle_manifest

    return resolve_bundle_manifest(
        manifest_path,
        None,
        plan.operand if plan is not None and plan.side.stored else None,
        {},
        {},
        new_variant=variant,
    )


def audit_set_bundle(
    result: NoBaselineSetResult, manifest: InstantiationManifest | None
) -> SetBundleAudit:
    """Check the members *result* audited against each other and *manifest*.

    Only members with a completed audit take part. A promise that a member
    outside that group could keep is not judged; it is named in ``notes``.
    """
    from ..bundle import build_bundle_snapshot_mixed
    from ..bundle_detectors import (
        _detect_duplicate_providers,
        _detect_manifest_ownership,
    )
    from .release_scope import scope_manifest_to_members

    members = {a.member: a.path for a in result.completed}
    if not members:
        return SetBundleAudit()
    manifest, note = scope_manifest_to_members(
        manifest, result.record, keep=frozenset(members)
    )
    snapshot = build_bundle_snapshot_mixed(members)
    findings = _detect_duplicate_providers(snapshot)
    if manifest is not None:
        findings += _detect_manifest_ownership(snapshot, manifest)
    return SetBundleAudit(
        findings=tuple(f.to_change() for f in findings),
        notes=(note,) if note else (),
    )
