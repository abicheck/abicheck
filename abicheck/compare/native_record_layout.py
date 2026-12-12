# SPDX-License-Identifier: Apache-2.0
"""Compare optional, identity-resolved CastXML layout observations."""

from __future__ import annotations

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.entities import RecordType
from ..model.native_record_layout import VirtualTableGroup


def observed_vtable_changes(old: RecordType, new: RecordType) -> list[Change] | None:
    before, after = old.native_record_layout, new.native_record_layout
    if (
        before is None
        or after is None
        or not before.vtable_groups
        or not after.vtable_groups
    ):
        return None
    left, right = before.vtable_groups, after.vtable_groups
    if {group.abi for group in left} != {group.abi for group in right}:
        return None

    def changed(
        kind: ChangeKind,
        a: tuple[VirtualTableGroup, ...],
        b: tuple[VirtualTableGroup, ...],
    ) -> Change:
        return make_change(
            kind,
            symbol=old.name,
            name=old.name,
            description=f"Compiler-reported vtable layout changed for {old.name}",
            old=repr(a),
            new=repr(b),
            entity_id=old.entity_id or new.entity_id,
        )

    changes = []
    if left[1:] != right[1:]:
        changes.append(
            changed(ChangeKind.SECONDARY_VTABLE_GROUP_CHANGED, left[1:], right[1:])
        )
    if left[0] != right[0] and old.resolved_vtable() == new.resolved_vtable():
        # The regular type diff already reports changes in the flat slot list.
        changes.append(changed(ChangeKind.TYPE_VTABLE_CHANGED, left[:1], right[:1]))
    return changes


def observed_virtual_base_change(
    old: RecordType, new: RecordType
) -> tuple[bool, Change | None]:
    before, after = old.native_record_layout, new.native_record_layout
    if before is None or after is None:
        return False, None
    left = dict(before.virtual_base_offsets_bits)
    right = dict(after.virtual_base_offsets_bits)
    if not left or left.keys() != right.keys():
        return False, None
    if left == right:
        return True, None
    return True, make_change(
        ChangeKind.VIRTUAL_BASE_OFFSET_CHANGED,
        symbol=old.name,
        name=old.name,
        old=repr(left),
        new=repr(right),
        entity_id=old.entity_id or new.entity_id,
    )
