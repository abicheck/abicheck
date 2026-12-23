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

"""A release's findings that belong to no single member, as ``DiffResult``\\ s.

The probe matrix, the cross-library (bundle) analysis and the release-level
public-surface reconciliation each fold into the release verdict and exit
without belonging to a library. A per-result format (JUnit suites, SARIF
runs) must render each of them, or it reports a clean release beside a
failing exit. :func:`release_global_results` is the one list those formats
walk, so a source cannot reach one of them and miss the other.

Each pseudo-result carries the policy its findings were scored under, so a
renderer resolves the same severity the exit did.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from ..checker_types import DiffResult
from ..policy.classification import Verdict
from ..workflows.release_public_surface import release_findings_verdict

if TYPE_CHECKING:
    from ..bundle_models import BundleDiffResult
    from ..model.change import Change
    from .release_public_surface_section import ReleasePublicSurfaceTerms

__all__ = [
    "BUNDLE_RESULT_NAME",
    "PUBLIC_SURFACE_RESULT_NAME",
    "bundle_as_diff_result",
    "release_global_results",
]

BUNDLE_RESULT_NAME = "<bundle>"
PUBLIC_SURFACE_RESULT_NAME = "<release public surface>"


def bundle_as_diff_result(bundle_result: BundleDiffResult) -> DiffResult:
    """The cross-library findings as a ``DiffResult``: ``BundleDiffResult``
    has no change buckets, so a minimal real result is built from
    ``bundle_findings.to_change()`` under the bundle's own policy."""
    return DiffResult(
        old_version="",
        new_version="",
        library=BUNDLE_RESULT_NAME,
        changes=[f.to_change() for f in bundle_result.bundle_findings],
        verdict=bundle_result.bundle_verdict,
        policy=bundle_result.policy,
        policy_file=bundle_result.policy_file,
    )


def _public_surface_as_diff_result(
    findings: Sequence[Change], bundle_result: BundleDiffResult | None
) -> DiffResult:
    """The release-level ``public_not_exported`` findings, under the bundle
    stage's policy pair: the one the release verdict scored them with too."""
    policy = bundle_result.policy if bundle_result is not None else "strict_abi"
    policy_file = bundle_result.policy_file if bundle_result is not None else None
    return DiffResult(
        old_version="",
        new_version="",
        library=PUBLIC_SURFACE_RESULT_NAME,
        changes=list(findings),
        verdict=Verdict(
            release_findings_verdict(findings, policy=policy, policy_file=policy_file)
        ),
        policy=policy,
        policy_file=policy_file,
    )


def release_global_results(
    *,
    matrix_result: DiffResult | None,
    bundle_result: BundleDiffResult | None,
    public_surface: ReleasePublicSurfaceTerms | None,
) -> list[DiffResult]:
    """Every release-global finding source that has findings.

    A stored comparison passes no *public_surface* terms: its document states
    the reconciliation without gating on it."""
    results: list[DiffResult] = []
    if matrix_result is not None:
        results.append(matrix_result)
    if bundle_result is not None and bundle_result.bundle_findings:
        results.append(bundle_as_diff_result(bundle_result))
    if public_surface is not None and public_surface.findings:
        results.append(
            _public_surface_as_diff_result(public_surface.findings, bundle_result)
        )
    return results
