# SPDX-License-Identifier: Apache-2.0
"""Interpret recorded coverage for individual SYCL source projections."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from ..model.sycl_source_projection import (
    incomplete_device_units,
    unavailable_device_sources,
)
from .fact_set import incomplete_families, surface_family_states
from .model import (
    CoverageStatus,
    DataLayer,
    ExtractorRecord,
    LayerConfidence,
    LayerCoverage,
)

if TYPE_CHECKING:
    from .source_abi import SourceAbiSurface


def sycl_source_coverage_gaps(surface: SourceAbiSurface) -> list[str]:
    gaps = unavailable_device_sources(surface)
    for target, device in surface.sycl_device_targets.items():
        if target in gaps:
            continue
        if unit_gap := incomplete_device_units(device):
            gaps[target] = unit_gap
        elif families := incomplete_families(surface_family_states(device)):
            gaps[target] = f"{', '.join(families)} incomplete"
    return [
        f"SYCL device {target} ({reason})" for target, reason in sorted(gaps.items())
    ]


def source_replay_record(
    surface: SourceAbiSurface, extractor: str, scope: str, failures: int, elapsed: float
) -> ExtractorRecord:
    """Summarize replay completeness across the host and selected device contexts."""
    parsed = int(surface.coverage.get("compile_units_parsed", 0) or 0)
    selected = int(surface.coverage.get("compile_units_selected", 0) or 0)
    details = [
        f"scope={scope}",
        f"{parsed}/{selected} TUs parsed",
        f"{failures} failures",
    ]
    details.append(f"{elapsed:.2f}s")
    if surface.coverage.get("scope_widened_to_full"):
        details.append("widened-to-full")
    device_gaps = sycl_source_coverage_gaps(surface)
    return ExtractorRecord(
        name=f"source_abi:{extractor}",
        status="ok" if parsed and not device_gaps else "partial",
        detail=", ".join([*details, *device_gaps]),
    )


def with_sycl_source_coverage(
    row: LayerCoverage, surface: SourceAbiSurface | None
) -> LayerCoverage:
    """Reflect device collection gaps in live and stored L4 coverage rows."""
    if (
        surface is None
        or row.layer != DataLayer.L4_SOURCE_ABI.value
        or row.status == CoverageStatus.NOT_COLLECTED
        or not (gaps := sycl_source_coverage_gaps(surface))
    ):
        return row
    added = [gap for gap in gaps if gap not in row.detail]
    confidence = row.confidence
    if confidence == LayerConfidence.HIGH:
        confidence = LayerConfidence.REDUCED
    return replace(
        row,
        status=CoverageStatus.PARTIAL,
        confidence=confidence,
        detail=", ".join(filter(None, [row.detail, *added])),
    )
