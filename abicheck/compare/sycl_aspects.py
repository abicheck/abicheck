# SPDX-License-Identifier: Apache-2.0
"""Compare launch requirements across DPC++ aspect-number layouts."""

from __future__ import annotations

from typing import Any

from ..model.sycl_aspect_layout import AspectLayout

# Stable in both DPC++ sycl/info/aspects.def layouts.
_COMMON = {
    1: "cpu",
    2: "gpu",
    3: "accelerator",
    4: "custom",
    5: "fp16",
    6: "fp64",
    9: "image",
    10: "online_compiler",
    11: "online_linker",
    12: "queue_profiling",
    13: "usm_device_allocations",
    14: "usm_host_allocations",
    15: "usm_shared_allocations",
    17: "usm_system_allocations",
}
# The older layout kept enum slots for removed extensions.
_RENUMBERED = {
    AspectLayout.ONEAPI_2025_3: {
        25: "ext_intel_mem_channel",
        26: "usm_atomic_host_allocations",
        27: "usm_atomic_shared_allocations",
        28: "atomic64",
        29: "ext_intel_device_info_uuid",
        32: "host_debuggable",
        40: "emulated",
    },
    AspectLayout.ONEAPI_2026_2: {
        25: "usm_atomic_host_allocations",
        26: "usm_atomic_shared_allocations",
        27: "atomic64",
        28: "ext_intel_device_info_uuid",
        31: "host_debuggable",
        38: "emulated",
    },
}

Aspect = str | tuple[int, AspectLayout | None]
_STABLE_NAMES = frozenset(_COMMON.values())


def stamp_default_layout(
    rows: list[dict[str, Any]], layout: AspectLayout | None
) -> list[dict[str, Any]]:
    """Supply container provenance only for images without their own stamp."""
    if layout is None:
        return rows
    return [
        row if "aspect_layout" in row else {**row, "aspect_layout": [int(layout)]}
        for row in rows
    ]


def aspect_layout(row: dict[str, Any]) -> AspectLayout | None:
    layout = row.get("aspect_layout")
    if (
        isinstance(layout, list)
        and len(layout) == 1
        and type(layout[0]) is int
        and layout[0] in AspectLayout._value2member_map_
    ):
        return AspectLayout(layout[0])
    return None


def decode_aspect(number: int, layout: AspectLayout | None) -> Aspect:
    if (name := _COMMON.get(number)) is not None:
        return name
    if layout is not None and (name := _RENUMBERED[layout].get(number)) is not None:
        return name
    return number, layout


def describe_added_aspects(
    old: set[Aspect] | None,
    new: set[Aspect] | None,
    old_layouts: set[AspectLayout | None],
) -> tuple[str, str] | None:
    if old is None or new is None:
        return None
    # An opaque requirement on an unversioned image could be one of the
    # renumbered aspects. The stable names remain comparable.
    old_unversioned = any(isinstance(item, tuple) and item[1] is None for item in old)
    if not any(
        (item in _STABLE_NAMES or not old_unversioned)
        if isinstance(item, str)
        else item[1] is not None and old_layouts == {item[1]}
        for item in new - old
    ):
        return None

    def names(items: set[Aspect]) -> str:
        return (
            ", ".join(
                sorted(
                    {item if isinstance(item, str) else str(item[0]) for item in items}
                )
            )
            or "none"
        )

    return names(old), names(new)
