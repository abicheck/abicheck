# SPDX-License-Identifier: Apache-2.0
"""Read recorded completeness for SYCL device source projections."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..buildsource.source_abi import SourceAbiSurface


def unavailable_device_sources(surface: SourceAbiSurface) -> dict[str, str]:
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


def incomplete_device_units(surface: SourceAbiSurface | None) -> str:
    """Describe a missing projection or incomplete translation-unit replay."""
    if surface is None:
        return "no device source projection"
    selected = surface.coverage.get("compile_units_selected", 0)
    parsed = surface.coverage.get("compile_units_parsed", 0)
    if type(selected) is int and type(parsed) is int and 0 < selected == parsed:
        return ""
    return f"{parsed}/{selected} TUs parsed"
