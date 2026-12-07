# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Compare public DPC++ device source facts within their own projection."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from .source_abi import EVIDENCE_TIER_L4
from .source_diff import diff_source_abi

if TYPE_CHECKING:
    from .source_abi import SourceAbiSurface


def diff_sycl_device_source(
    old: SourceAbiSurface, new: SourceAbiSurface
) -> list[Change]:
    """Compare only like device contexts with all selected TUs present."""
    old_unavailable = _unavailable_targets(old)
    new_unavailable = _unavailable_targets(new)
    targets = (
        old.sycl_device_targets.keys()
        | new.sycl_device_targets.keys()
        | old_unavailable.keys()
        | new_unavailable.keys()
    )
    changes = []
    for target in sorted(targets):
        changes.extend(
            _diff_device_target(
                target,
                old.sycl_device_targets.get(target),
                new.sycl_device_targets.get(target),
                old_unavailable.get(target),
                new_unavailable.get(target),
            )
        )
    return changes


def _diff_device_target(
    target: str,
    old: SourceAbiSurface | None,
    new: SourceAbiSurface | None,
    old_unavailable: str | None,
    new_unavailable: str | None,
) -> list[Change]:
    context = f"SYCL device {target}"
    old_status = old_unavailable or _incomplete_replay(old)
    new_status = new_unavailable or _incomplete_replay(new)
    if old_status or new_status:
        return [
            Change(
                kind=ChangeKind.SOURCE_FACT_COVERAGE_INCOMPLETE,
                symbol=context,
                description=f"{context} source facts could not be compared.",
                old_value=old_status or "complete",
                new_value=new_status or "complete",
                source_location=f"[{EVIDENCE_TIER_L4}]",
            )
        ]
    assert old is not None and new is not None
    return [
        replace(change, symbol=f"{change.symbol} [{context}]")
        for change in diff_source_abi(old, new)
    ]


def _unavailable_targets(surface: SourceAbiSurface) -> dict[str, str]:
    legacy = surface.coverage.get("sycl_device_replay_unavailable")
    unavailable = {"spir64": legacy} if isinstance(legacy, str) else {}
    raw = surface.coverage.get("sycl_device_unavailable")
    if isinstance(raw, dict):
        unavailable.update(
            (target, reason)
            for target, reason in raw.items()
            if isinstance(target, str) and isinstance(reason, str)
        )
    return unavailable


def _incomplete_replay(surface: SourceAbiSurface | None) -> str:
    if surface is None:
        return "no device source projection"
    coverage = surface.coverage
    selected = coverage.get("compile_units_selected", 0)
    parsed = coverage.get("compile_units_parsed", 0)
    return "" if selected and parsed == selected else f"{parsed}/{selected} TUs parsed"
