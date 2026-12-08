# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Compare public DPC++ device source facts within their own projection."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from ..buildsource.source_abi import EVIDENCE_TIER_L4
from ..buildsource.source_diff import diff_source_abi
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.sycl_facts import SYCL_DEVICE_SOURCE_MARKER
from ..model.sycl_source_projection import (
    incomplete_device_units,
    unavailable_device_sources,
)

if TYPE_CHECKING:
    from ..buildsource.source_abi import SourceAbiSurface


def diff_sycl_device_source(
    old: SourceAbiSurface, new: SourceAbiSurface
) -> list[Change]:
    """Compare only like device contexts with all selected TUs present."""
    old_unavailable = unavailable_device_sources(old)
    new_unavailable = unavailable_device_sources(new)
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
    old_status = old_unavailable or incomplete_device_units(old)
    new_status = new_unavailable or incomplete_device_units(new)
    if old_status or new_status:
        return [
            Change(
                kind=ChangeKind.SOURCE_FACT_COVERAGE_INCOMPLETE,
                symbol=context,
                description=f"{context} source facts could not be compared.",
                old_value=old_status or "complete",
                new_value=new_status or "complete",
                source_location=f"[{EVIDENCE_TIER_L4}]",
                source_device_target=target,
            )
        ]
    assert old is not None and new is not None
    return [
        replace(
            change,
            symbol=f"{change.symbol}{SYCL_DEVICE_SOURCE_MARKER}{target}]",
            source_device_target=target,
            source_device_symbol=change.symbol,
        )
        for change in diff_source_abi(old, new)
    ]
