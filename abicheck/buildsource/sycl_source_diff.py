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

_CONTEXT = "SYCL device spir64"


def diff_sycl_device_source(
    old: SourceAbiSurface, new: SourceAbiSurface
) -> list[Change]:
    """Compare only like device contexts with all selected TUs present."""
    old_device = old.sycl_spir64
    new_device = new.sycl_spir64
    if not (
        old_device is not None
        or new_device is not None
        or old.coverage.get("sycl_device_replay_unavailable")
        or new.coverage.get("sycl_device_replay_unavailable")
    ):
        return []
    old_status = _incomplete_replay(old)
    new_status = _incomplete_replay(new)
    if old_status or new_status:
        return [
            Change(
                kind=ChangeKind.SOURCE_FACT_COVERAGE_INCOMPLETE,
                symbol=_CONTEXT,
                description=f"{_CONTEXT} source facts could not be compared.",
                old_value=old_status or "complete",
                new_value=new_status or "complete",
                source_location=f"[{EVIDENCE_TIER_L4}]",
            )
        ]
    assert old_device is not None and new_device is not None
    return [
        replace(change, symbol=f"{change.symbol} [{_CONTEXT}]")
        for change in diff_source_abi(old_device, new_device)
    ]


def _incomplete_replay(surface: SourceAbiSurface) -> str:
    unavailable = surface.coverage.get("sycl_device_replay_unavailable")
    if unavailable:
        return str(unavailable)
    if surface.sycl_spir64 is None:
        return "no device source projection"
    coverage = surface.sycl_spir64.coverage
    selected = coverage.get("compile_units_selected", 0)
    parsed = coverage.get("compile_units_parsed", 0)
    return "" if selected and parsed == selected else f"{parsed}/{selected} TUs parsed"
