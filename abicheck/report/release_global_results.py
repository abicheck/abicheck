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

from typing import TYPE_CHECKING

from ..checker_types import DiffResult

if TYPE_CHECKING:
    from ..bundle_models import BundleDiffResult
    from .release_document import ReleaseEvaluation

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


def _public_surface_as_diff_result(ev: ReleaseEvaluation) -> DiffResult | None:
    """The release-level ``public_not_exported`` findings. A stored
    comparison does not score them (its document states the reconciliation
    without gating on it), so it contributes none here."""
    findings = ev.public_surface.findings if ev.public_surface is not None else ()
    if not findings:
        return None
    # The bundle stage scores under the release's own policy pair, the one the
    # release verdict applied to these findings too.
    bundle = ev.bundle_result
    result = DiffResult(
        old_version="",
        new_version="",
        library=PUBLIC_SURFACE_RESULT_NAME,
        changes=list(findings),
    )
    if bundle is not None:
        result.policy, result.policy_file = bundle.policy, bundle.policy_file
    return result


def release_global_results(ev: ReleaseEvaluation) -> list[DiffResult]:
    """Every release-global finding source of *ev* that has findings."""
    results: list[DiffResult] = []
    if ev.matrix_result is not None:
        results.append(ev.matrix_result)
    if ev.bundle_result is not None and ev.bundle_result.bundle_findings:
        results.append(bundle_as_diff_result(ev.bundle_result))
    surface = _public_surface_as_diff_result(ev)
    if surface is not None:
        results.append(surface)
    return results
