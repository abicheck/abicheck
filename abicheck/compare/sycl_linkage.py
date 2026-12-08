# SPDX-License-Identifier: Apache-2.0
"""Compare device functions whose implementations are required by SYCL kernels."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind


@dataclass(frozen=True)
class _Calls:
    defined: frozenset[str]
    required: frozenset[str]
    announced: frozenset[str] | None


@dataclass
class _LinkageInventory:
    calls: dict[tuple[str, str], _Calls | None] = field(default_factory=dict)
    providers: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    registered_providers: dict[str, set[str]] = field(
        default_factory=lambda: defaultdict(set)
    )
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
        if image.get("registered") is False:
            continue  # A wrapper with a known-empty registry cannot supply a function.
        target = image["target"]
        declared = row.get("exported_symbols")
        if declared is None:
            inventory.unread_targets.add(target)
        elif image.get("registered") is True:
            proven = set(declared).intersection(image["exports"])
            inventory.providers[target].update(proven)
            inventory.registered_providers[target].update(proven)
        else:
            # Older snapshots do not establish how the wrapper registered this image.
            inventory.providers[target].update(image["exports"])
            inventory.providers[target].update(declared)
        declared_imports = image.get("declared_imports")
        for kernel in row["kernels"]:
            calls = image["kernels"].get(kernel, {})
            required = frozenset(calls.get("required", ()))
            linkage = _Calls(
                frozenset(calls.get("defined", ())),
                required,
                required.intersection(declared_imports)
                if declared_imports is not None
                else None,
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
        supplied = before.registered_providers[target].intersection(
            previous.announced or ()
        )
        available = after.providers[target]
        if current.announced is not None:
            available = available.intersection(current.announced)
        lost = (
            ((previous.defined | supplied) & current.required)
            - available
            - reported_exports
        )
        for name in sorted(lost):
            changes.append(
                make_change(
                    ChangeKind.SYCL_DEVICE_EXPORT_REMOVED,
                    symbol=name,
                    field_name=f"{kernel} on {target}",
                    old="defined" if name in previous.defined else "provided",
                    new="required",
                    description=(
                        f"SYCL kernel {kernel} on {target} lost its device-side "
                        f"provider for function {name}."
                    ),
                )
            )
    return changes
