# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""Compare the members of a union that both versions declare."""

from __future__ import annotations

from collections.abc import Hashable

from ..diff_helpers import _field_type_genuinely_changed, make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.entities import RecordType, TypeField
from ..name_classification import canonicalize_type_name
from .member_renames import Slot, member_renames, rename_change
from .nameless_spelling import declarator_of, is_nameless


def union_members_known(record: RecordType) -> bool:
    """Whether an empty member list of union *record* means it has none.

    A union with a size and no member is one the debug information did not
    describe in full: an empty union has size 0 in C and 1 byte in C++.
    """
    return bool(record.fields or record.is_opaque or (record.size_bits or 0) <= 8)


def _slot(member: TypeField, record: RecordType) -> Slot:
    held: Hashable = canonicalize_type_name(member.type)
    if is_nameless(member.type):
        # No evidence that two members have the same type: only what it holds is.
        shape = (record.embedded_aggregates or {}).get(member.name)
        held = (shape or member.name, declarator_of(member.type))
    return member.name, (held, member.offset_bits, member.bitfield_bits)


def diff_union_members(
    before: RecordType, after: RecordType, *, cv_facts_reliable: bool
) -> list[Change]:
    # Bare, not the qualified matching key -- see diff_types._diff_types.
    name = before.name
    entity_id = before.entity_id or after.entity_id
    old = {f.name: f for f in before.fields}
    new = {f.name: f for f in after.fields}
    renames = member_renames(
        [_slot(f, before) for f in old.values()],
        [_slot(f, after) for f in new.values()],
        is_union=True,
    )
    changes: list[Change] = []

    def report(kind: ChangeKind, member: str, was: str | None, now: str | None) -> None:
        changes.append(
            make_change(
                kind,
                symbol=name,
                name=name,
                detail=member,
                field_name=member,
                old_value=was,
                new_value=now,
                entity_id=entity_id,
            )
        )

    for member, was in old.items():
        now = new.get(member)
        if member in renames:
            changes.append(
                rename_change(name, member, renames[member], entity_id=entity_id)
            )
        elif now is None:
            report(ChangeKind.UNION_FIELD_REMOVED, member, was.type, None)
        elif _field_type_genuinely_changed(
            was.type, now.type, cv_facts_reliable=cv_facts_reliable
        ):
            report(ChangeKind.UNION_FIELD_TYPE_CHANGED, member, was.type, now.type)
    taken = set(renames.values())
    for member, now in new.items():
        if member not in old and member not in taken:
            report(ChangeKind.UNION_FIELD_ADDED, member, None, now.type)
    return changes
