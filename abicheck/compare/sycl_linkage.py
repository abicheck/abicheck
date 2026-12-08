# SPDX-License-Identifier: Apache-2.0
"""Compare device functions that move from a kernel's definition to its imports."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind


@dataclass
class _LinkageInventory:
    calls: dict[tuple[str, str], tuple[frozenset[str], frozenset[str]] | None] = field(
        default_factory=dict
    )
    providers: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    unread_targets: set[str | None] = field(default_factory=set)


def _inventory(rows: list[dict[str, Any]]) -> _LinkageInventory:
    inventory = _LinkageInventory()
    for row in rows:
        image = row.get("kernel_linkage")
        if image is None:
            inventory.unread_targets.add(
                (row.get("kernel_arguments") or {}).get("target")
            )
            continue
        target = image["target"]
        inventory.providers[target].update(image["exports"])
        declared = row.get("exported_symbols")
        if declared is None:
            inventory.unread_targets.add(target)
        else:
            inventory.providers[target].update(declared)
        for kernel in row["kernels"]:
            calls = image["kernels"].get(kernel, {})
            linkage = (
                frozenset(calls.get("defined", ())),
                frozenset(calls.get("required", ())),
            )
            key = (target, kernel)
            inventory.calls[key] = (
                linkage if inventory.calls.get(key, linkage) == linkage else None
            )
    return inventory


def compare_sycl_linkage(
    old: list[dict[str, Any]],
    new: list[dict[str, Any]],
    reported_exports: set[str],
) -> list[Change]:
    before, after = _inventory(old), _inventory(new)
    unread = before.unread_targets | after.unread_targets
    if None in unread:
        return []
    changes = []
    for target, kernel in sorted(before.calls.keys() & after.calls.keys()):
        previous = before.calls[target, kernel]
        current = after.calls[target, kernel]
        if previous is None or current is None or target in unread:
            continue
        lost = (previous[0] & current[1]) - after.providers[target] - reported_exports
        for name in sorted(lost):
            changes.append(
                make_change(
                    ChangeKind.SYCL_DEVICE_EXPORT_REMOVED,
                    symbol=name,
                    field_name=f"{kernel} on {target}",
                    old="defined",
                    new="required",
                    description=(
                        f"SYCL kernel {kernel} on {target} now requires an external "
                        f"implementation of device function {name}, previously defined in its image."
                    ),
                )
            )
    return changes
