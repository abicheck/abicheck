# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Compact review facts that do not belong in the legacy report monolith."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from ..policy.acknowledgment_breaks import accepted_break_ids
from .review_groups import build_review_groups

if TYPE_CHECKING:
    from collections.abc import Sequence

    from ..checker_types import DiffResult
    from .envelope import ReportEnvelope
    from .finding import ReportFinding


def review_groups_for(
    findings: Sequence[ReportFinding],
    envelope: ReportEnvelope | None = None,
) -> tuple[dict[str, object], ...]:
    """Review groups over *findings*, gated under *envelope*'s own scheme."""
    config = None if envelope is None else envelope.severity_config
    accepted = frozenset() if envelope is None else accepted_break_ids(envelope.result)
    tiers = () if envelope is None else envelope.result.evidence_tiers
    return tuple(
        group.to_dict()
        for group in build_review_groups(
            findings,
            severity_config=config,
            accepted=accepted,
            evidence_tiers=tiers,
        )
    )


def use_cases_by_group(
    groups: Sequence[dict[str, object]],
    use_cases: dict[str, tuple[str, ...]] | None,
) -> dict[str, tuple[str, ...]]:
    """``compare --use-cases``: per review group, the sorted union of its
    member findings' use cases (``UseCaseImpact.use_cases_by_finding``).

    Only groups some use case reaches appear; ``{}`` when the attribution
    never ran.
    """
    if not use_cases:
        return {}
    out: dict[str, tuple[str, ...]] = {}
    for group in groups:
        members = cast("Sequence[object]", group.get("member_finding_ids") or ())
        names = {n for fid in members for n in use_cases.get(str(fid), ())}
        if names:
            out[str(group.get("group_id"))] = tuple(sorted(names))
    return out


def compact_coverage_warnings(warnings: Sequence[str]) -> tuple[str, ...]:
    """Keep material limitations; routine applicability stays in detail output."""
    from ..confidence import DEPTH_EXCLUSION_PREFIX

    material = []
    for warning in warnings:
        lowered = warning.lower()
        # Detectors the explicitly requested --depth excludes: scope, not a gap.
        if warning.startswith(DEPTH_EXCLUSION_PREFIX):
            continue
        if warning.startswith("Detector '") and not any(
            word in lowered for word in ("failed", "required", "asymmetric")
        ):
            continue
        material.append(warning)
    return tuple(material[:6])


def not_comparable_warnings(result: DiffResult) -> tuple[str, ...]:
    """``analysis_assurance``'s not-comparable notes (ADR-062 D14), each
    prefixed with the partial status, for the bounded digest."""
    from ..policy.analysis_assurance import analysis_assurance_report_dict

    block = analysis_assurance_report_dict(result) or {}
    return tuple(
        f"Analysis assurance {str(block.get('status', 'partial')).upper()}: {note}"
        for note in block.get("notes", ()) or ()
        if isinstance(note, str) and note.startswith("not comparable")
    )


def compact_evidence_summary(result: DiffResult) -> str:
    rows = getattr(result, "layer_coverage", ()) or ()
    present = {
        str(row.get("layer"))
        for row in rows
        if isinstance(row, dict) and row.get("status") == "present"
    }
    names = []
    if "L0" in present:
        names.append("binary exports")
    if "L2" in present:
        names.append("public headers/signatures")
    if "L1" in present:
        names.append("debug-derived compiled layout")
    if not names:
        names.append("recorded snapshot facts")
    limits = []
    if "L1" not in present:
        limits.append("no debug-derived layout verification")
    if "L4_source_abi" not in present:
        limits.append("no source replay")
    summary = ", ".join(names)
    return f"{summary}; {', '.join(limits)}" if limits else summary
