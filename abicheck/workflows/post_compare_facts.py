# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Report facts ``checker.compare`` attaches to a finished ``DiffResult``:
each needs both operands, and none changes a finding or the verdict."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..buildsource.source_inputs import SourceReadLicence
    from ..checker_types import DiffResult
    from ..model import AbiSnapshot
    from ..policy.public_surface_query import ComparisonPublicSurfaces


def attach_post_compare_facts(
    result: DiffResult,
    old: AbiSnapshot | None,
    new: AbiSnapshot,
    *,
    pattern_preprocessor_scan: bool,
    old_source_licence: SourceReadLicence | None = None,
    new_source_licence: SourceReadLicence | None = None,
    public_surfaces: ComparisonPublicSurfaces | None = None,
) -> None:
    """Set ``result.pattern_preprocessor_scan`` (when requested) and
    ``result.export_resolution`` (each side's export table classified
    against its own contract, ``buildsource.export_resolution``, read from
    the comparison's shared *public_surfaces*; ``None``
    for a side with no export table or no header provenance)."""
    if pattern_preprocessor_scan:
        from .pattern_preprocessor_scan import compute_pattern_preprocessor_scan_for

        result.pattern_preprocessor_scan = compute_pattern_preprocessor_scan_for(
            old,
            new,
            old_source_licence=old_source_licence,
            new_source_licence=new_source_licence,
        )
    from ..buildsource.export_resolution import contract_export_resolution

    sides = {
        "old": None
        if old is None
        else contract_export_resolution(old, public_surfaces),
        "new": contract_export_resolution(new, public_surfaces),
    }
    if any(r is not None for r in sides.values()):
        result.export_resolution = {
            k: (None if r is None else r.to_dict()) for k, r in sides.items()
        }
