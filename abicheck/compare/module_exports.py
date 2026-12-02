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
        or not old.is_extern_c
        or not new.is_extern_c
        or old.mangled != new.mangled
        or not is_binary_exported(old)
        or not is_binary_exported(new)
    ):
        return []
    old_module, old_exported = before
    new_module, new_exported = after
    if before == after or not (old_exported or new_exported):
        return []
    direction = "no longer exported" if old_exported else "now exported"
    module = old_module if old_exported else new_module
    description = f"Function {new.name} is {direction} to importers of module {module}"
    old_value = "exported" if old_exported else "not exported"
    new_value = "exported" if new_exported else "not exported"
    if old_module != new_module:
        old_value = old_module if old_exported else old_value
        new_value = new_module if new_exported else new_value
        if old_exported and new_exported:
            description = (
                f"Function {new.name} moved from module {old_module} to {new_module}"
            )
    return [
        make_change(
            ChangeKind.FUNC_REMOVED if old_exported else ChangeKind.FUNC_ADDED,
            symbol=mangled,
            name=new.name,
            description=description,
            old_value=old_value,
            new_value=new_value,
            entity_id=old.entity_id or new.entity_id,
        )
    ]
