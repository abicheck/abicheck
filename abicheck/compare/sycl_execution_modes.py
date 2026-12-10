# SPDX-License-Identifier: Apache-2.0
"""Match explicit SPIR-V launch requirements on the same device target."""

from __future__ import annotations

from typing import Any

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.sycl_facts import SpirvEntryPoints

_RESOURCES = ("shared_local_memory_size", "named_barrier_count")
_SUBGROUP = "reqd_sub_group_size"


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


def _spirv_requirements(
    kernel: str, rows: list[dict[str, Any]]
) -> dict[str, dict[str, int | None]]:
    targets: dict[str, dict[str, int | None]] = {}
    for row in rows:
        target = sycl_image_target(row)
        if target is None:
            return {}
        modes = row.get("kernel_execution_modes", {}).get(kernel)
        size = modes.get("subgroup_size", 0) if modes is not None else None
        # A conflicting host property leaves the applicable launch size unknown.
        declared = row.get(_SUBGROUP, [size])
        if size and (declared is None or tuple(declared) != (size,)):
            size = None
        current = {resource: (modes or {}).get(resource) for resource in _RESOURCES}
        current["subgroup_size"] = size
        previous = targets.get(target, current)
        targets[target] = {
            name: actual if previous[name] == actual else None
            for name, actual in current.items()
        }
    return targets


def compare_spirv_execution_modes(
    kernel: str, old: list[dict[str, Any]], new: list[dict[str, Any]]
) -> tuple[dict[str | None, tuple[int, int]], list[Change]]:
    before, after = _spirv_requirements(kernel, old), _spirv_requirements(kernel, new)
    distinguish_targets = len(before) > 1 or len(after) > 1
    subgroups = {}
    changes = []
    for target in sorted(before.keys() & after.keys()):
        field = target if distinguish_targets else None
        left, right = before[target], after[target]
        old_size, new_size = left["subgroup_size"], right["subgroup_size"]
        if old_size is not None and new_size and old_size != new_size:
            subgroups[field] = old_size, new_size
        previous, increased = {}, {}
        for resource in _RESOURCES:
            was, now = left[resource], right[resource]
            if was is not None and now is not None and was < now:
                previous[resource], increased[resource] = was, now
        if increased:
            changes.append(
                make_change(
                    ChangeKind.SYCL_KERNEL_DEVICE_RESOURCES_INCREASED,
                    symbol=kernel,
                    detail=f" on {field}" if field else "",
                    field_name=field,
                    old=str(previous),
                    new=str(increased),
                )
            )
    return subgroups, changes


def launch_size_change(
    kernel: str,
    target: str | None,
    old: dict[str, list[int]],
    new: dict[str, list[int]],
) -> Change:
    return make_change(
        ChangeKind.SYCL_KERNEL_LAUNCH_SIZE_REQUIRED,
        symbol=kernel,
        detail=f" on {target}" if target else "",
        field_name=target,
        old=str(old),
        new=str(new),
    )


def compare_standalone_spirv_launch(
    old: SpirvEntryPoints, new: SpirvEntryPoints
) -> list[Change]:
    before, after = old.execution_modes, new.execution_modes
    if old.target != new.target or before is None or after is None:
        return []
    old_image = {
        "kernel_arguments": {"target": old.target},
        "kernel_execution_modes": before,
    }
    new_image = {
        "kernel_arguments": {"target": new.target},
        "kernel_execution_modes": after,
    }
    changes = []
    for kernel in sorted(before.keys() & after.keys()):
        subgroups, resources = compare_spirv_execution_modes(
            kernel, [old_image], [new_image]
        )
        changes.extend(resources)
        for target, (previous, required) in subgroups.items():
            changes.append(
                launch_size_change(
                    kernel,
                    target,
                    {_SUBGROUP: [previous]} if previous else {},
                    {_SUBGROUP: [required]},
                )
            )
    return changes
