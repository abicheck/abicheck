# SPDX-License-Identifier: Apache-2.0
"""Observe named module re-export changes without inferring transitive visibility."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..detector_registry import registry
from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from .declined_comparisons import record_declined

if TYPE_CHECKING:
    from ..model import AbiSnapshot


@registry.detector("module_reexports")
def diff_module_reexports(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    before, after = old.module_reexports or {}, new.module_reexports or {}
    changes: list[Change] = []
    for module in sorted(before.keys() | after.keys()):
        old_targets, new_targets = before.get(module), after.get(module)
        if old_targets is None or new_targets is None:
            record_declined(
                module, "direct module re-exports were not observed on both sides"
            )
            continue
        old_edges, new_edges = set(old_targets), set(new_targets)
        for target in sorted(old_edges ^ new_edges):
            removed = target in old_edges
            changes.append(
                make_change(
                    ChangeKind.MODULE_REEXPORT_REMOVED
                    if removed
                    else ChangeKind.MODULE_REEXPORT_ADDED,
                    symbol=f"{module} -> {target}",
                    name=module,
                    detail=target,
                    old_value=target if removed else None,
                    new_value=None if removed else target,
                )
            )
    return changes
