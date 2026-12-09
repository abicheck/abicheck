# SPDX-License-Identifier: Apache-2.0
"""Compare the members of an unnamed aggregate used by a named field."""

from ..diff_helpers import _field_type_genuinely_changed, make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.entities import EmbeddedAggregate, RecordType


def embedded_aggregate_changes(
    name: str, before: RecordType, after: RecordType
) -> list[Change]:
    """A missing shape on an older snapshot is unknown."""
    old_shapes = before.embedded_aggregates or {}
    new_shapes = after.embedded_aggregates or {}
    changes: list[Change] = []
    for field in sorted(old_shapes.keys() & new_shapes.keys()):
        old, new = old_shapes[field], new_shapes[field]
        if old.kind == new.kind:
            changes.extend(_compare_members(name, field, old, new, before, after))
    return changes


def _compare_members(
    name: str,
    field: str,
    old: EmbeddedAggregate,
    new: EmbeddedAggregate,
    before: RecordType,
    after: RecordType,
) -> list[Change]:
    removed, added, changed = (
        (
            ChangeKind.UNION_FIELD_REMOVED,
            ChangeKind.UNION_FIELD_ADDED,
            ChangeKind.UNION_FIELD_TYPE_CHANGED,
        )
        if old.kind == "union"
        else (
            ChangeKind.TYPE_FIELD_REMOVED,
            ChangeKind.TYPE_FIELD_ADDED,
            ChangeKind.TYPE_FIELD_TYPE_CHANGED,
        )
    )
    prior = {member.name: member for member in old.members}
    current = {member.name: member for member in new.members}

    def emit(
        kind: ChangeKind, member: str, old_value: str | None, new_value: str | None
    ) -> Change:
        path = f"{field}.{member}"
        return make_change(
            kind,
            symbol=name,
            detail=path,
            field_name=path,
            old=old_value,
            new=new_value,
            qualified_name=after.qualified_name or before.qualified_name,
            entity_id=before.entity_id or after.entity_id,
        )

    changes: list[Change] = []
    for member, earlier in prior.items():
        later = current.get(member)
        if later is None:
            changes.append(emit(removed, member, earlier.type, None))
            continue
        if _field_type_genuinely_changed(
            earlier.type, later.type, cv_facts_reliable=True
        ):
            changes.append(emit(changed, member, earlier.type, later.type))
        if earlier.bitfield_bits != later.bitfield_bits:
            changes.append(
                emit(
                    ChangeKind.FIELD_BITFIELD_CHANGED,
                    member,
                    f"bits={earlier.bitfield_bits}",
                    f"bits={later.bitfield_bits}",
                )
            )
    changes.extend(
        emit(added, member, None, later.type)
        for member, later in current.items()
        if member not in prior
    )
    return changes
