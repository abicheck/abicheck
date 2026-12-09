# SPDX-License-Identifier: Apache-2.0
"""Match explicit SPIR-V subgroup requirements on the same device target."""

from __future__ import annotations

from typing import Any


def sycl_image_target(row: dict[str, Any]) -> str | None:
    image = row.get("kernel_arguments")
    if image is None:
        return None
    target = image.get("target")
    if not isinstance(target, str) or target in ("", "unknown"):
        return None
    if image.get("format") in ("zebin", "cubin") and "@" not in target:
        return None  # Do not pair unqualified native GPU targets.
    return target


def _spirv_subgroups(kernel: str, rows: list[dict[str, Any]]) -> dict[str, int | None]:
    targets: dict[str, int | None] = {}
    for row in rows:
        target = sycl_image_target(row)
        if target is None:
            return {}
        modes = row.get("kernel_execution_modes", {}).get(kernel)
        size = modes.get("subgroup_size", 0) if modes is not None else None
        # A conflicting host property leaves the applicable launch size unknown.
        declared = row.get("reqd_sub_group_size", [size])
        if size and (declared is None or tuple(declared) != (size,)):
            size = None
        targets[target] = size if targets.get(target, size) == size else None
    return targets


def changed_spirv_subgroups(
    kernel: str, old: list[dict[str, Any]], new: list[dict[str, Any]]
) -> dict[str | None, tuple[int, int]]:
    before, after = _spirv_subgroups(kernel, old), _spirv_subgroups(kernel, new)
    distinguish_targets = len(before) > 1 or len(after) > 1
    return {
        (target if distinguish_targets else None): (left, right)
        for target in sorted(before.keys() & after.keys())
        if (left := before[target]) is not None
        and (right := after[target])
        and left != right
    }
