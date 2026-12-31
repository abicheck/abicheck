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

"""Confidence-qualified evidence-coverage rows for single layers and two-sided reports.

A header-derived layer is *present* whenever a snapshot came from headers, but
a header set that parsed and declared nothing is not high-confidence
public-surface evidence: every declaration the other side has then reads as
added or removed against it. The coverage table states that with the existing
:class:`~abicheck.buildsource.model.LayerConfidence` vocabulary (``reduced``),
never with a new tier.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..model.empty_header_surface import header_surface_declares_nothing
from .model import CoverageStatus, LayerConfidence, LayerCoverage

if TYPE_CHECKING:
    from ..model import AbiSnapshot

__all__ = [
    "LAYER_NAMES",
    "compact_coverage",
    "compare_side_coverage_lines",
    "header_layer_coverage",
    "read_headers",
    "side_status_label",
]


def read_headers(snapshot: AbiSnapshot | None) -> bool:
    """Whether *snapshot* surely read public headers.

    An old dump that only had debug info can carry a guessed ``from_headers``.
    """
    return bool(
        snapshot and snapshot.from_headers and not snapshot.from_headers_inferred
    )


def header_layer_coverage(snap: AbiSnapshot) -> LayerCoverage:
    """The L2 coverage row for one side's snapshot (``from_headers`` provenance)."""
    has_headers = read_headers(snap)
    if not has_headers:
        return LayerCoverage(
            layer="L2",
            status=CoverageStatus.NOT_COLLECTED,
            confidence=LayerConfidence.UNKNOWN,
        )
    if header_surface_declares_nothing(snap):
        return LayerCoverage(
            layer="L2",
            status=CoverageStatus.PRESENT,
            confidence=LayerConfidence.REDUCED,
            detail="header-scoped, zero public declarations",
        )
    return LayerCoverage(
        layer="L2",
        status=CoverageStatus.PRESENT,
        confidence=LayerConfidence.HIGH,
        detail="header-scoped",
    )


def side_status_label(cov: LayerCoverage | None) -> str:
    """One side's status word, with a reduced-confidence layer named as such."""
    if cov is None:
        return "not_collected"
    if cov.confidence == LayerConfidence.REDUCED:
        return f"{cov.status.value} (reduced)"
    return cov.status.value


# Human-readable layer names, ordered shallow->deep, shared by the coverage
# table and the asymmetry finding so both speak the same vocabulary.
LAYER_NAMES: dict[str, str] = {
    "L0": "L0 binary metadata",
    "L1": "L1 debug info",
    "L2": "L2 public header AST",
    "L3_build": "L3 build context",
    "L4_source_abi": "L4 source ABI replay",
    "L5_source_graph": "L5 source graph summary",
}


def compact_coverage(old: list[LayerCoverage], new: list[LayerCoverage]) -> str:
    """Show both sides when they differ, retaining reduced-confidence labels."""
    before = {row.layer: row for row in old}
    after = {row.layer: row for row in new}
    fields = []
    for layer in LAYER_NAMES:
        left = side_status_label(before.get(layer))
        right = side_status_label(after.get(layer))
        status = right if left == right else f"{left}->{right}"
        fields.append(f"{layer.split('_')[0]}={status}")
    return "Evidence coverage: " + " ".join(fields) + " (old->new, -v for details)"


def compare_side_coverage_lines(
    old_intrinsic: list[LayerCoverage],
    old_optional: list[LayerCoverage],
    new_intrinsic: list[LayerCoverage],
    new_optional: list[LayerCoverage],
) -> list[str]:
    """Render old/new layer coverage so mixed-evidence compares are explicit."""
    old_by_layer = {c.layer: c for c in (*old_intrinsic, *old_optional)}
    new_by_layer = {c.layer: c for c in (*new_intrinsic, *new_optional)}
    lines = ["Evidence coverage by side:"]
    for layer, name in LAYER_NAMES.items():
        old = old_by_layer.get(layer)
        new = new_by_layer.get(layer)
        old_status = side_status_label(old)
        new_status = side_status_label(new)
        marker = " (asymmetric)" if old_status != new_status else ""
        lines.append(f"  {name:<26} old={old_status:<13} new={new_status}{marker}")
    return lines
