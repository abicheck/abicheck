# SPDX-License-Identifier: Apache-2.0
"""Compare import visibility while the C-linkage binary export stays."""

from __future__ import annotations

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Function
from ..model.surface_facts import is_binary_exported


def module_export_changes(mangled: str, old: Function, new: Function) -> list[Change]:
    before, after = old.module_export, new.module_export
    if (
        before is None
        or after is None
        or before[0] != after[0]
        or before[1] == after[1]
        or not old.is_extern_c
        or not new.is_extern_c
        or old.mangled != new.mangled
        or not is_binary_exported(old)
        or not is_binary_exported(new)
    ):
        return []
    direction = "no longer exported" if before[1] else "now exported"
    return [
        make_change(
            ChangeKind.FUNC_REMOVED if before[1] else ChangeKind.FUNC_ADDED,
            symbol=mangled,
            name=new.name,
            description=f"Function {new.name} is {direction} to importers of module {after[0]}",
            old_value="exported" if before[1] else "not exported",
            new_value="exported" if after[1] else "not exported",
            entity_id=old.entity_id or new.entity_id,
        )
    ]
