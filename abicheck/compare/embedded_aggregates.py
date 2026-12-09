# SPDX-License-Identifier: Apache-2.0
"""Compare unnamed aggregates used by named fields or injecting members."""

from ..diff_helpers import _field_type_genuinely_changed, make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Variable
from ..model.entities import EmbeddedAggregate, RecordType


def variable_aggregate_changes(
    symbol: str, before: Variable, after: Variable
) -> list[Change]:
    old, new = before.embedded_aggregate, after.embedded_aggregate
    if old is None or new is None or old == new:
        return []
    if (
        old.kind == new.kind
        and len(old.members) == len(new.members)
        and all(
            left.name == right.name
            and left.bitfield_bits == right.bitfield_bits
            and not _field_type_genuinely_changed(
                left.type, right.type, cv_facts_reliable=True
            )
            for left, right in zip(old.members, new.members, strict=True)
        )
    ):
        return []
    return [
        make_change(
            ChangeKind.VAR_TYPE_CHANGED,
            symbol=symbol,
            entity_id=before.entity_id or after.entity_id,
            old=_aggregate_spelling(old),
            new=_aggregate_spelling(new),
            description=f"Member declarations changed in the unnamed aggregate of {before.name}.",
        )
    ]


def _aggregate_spelling(aggregate: EmbeddedAggregate) -> str:
    members = [
        f"{member.type} {member.name}"
        + (f": {member.bitfield_bits}" if member.bitfield_bits is not None else "")
        for member in aggregate.members
    ]
    return f"{aggregate.kind} {{ {'; '.join(members)}; }}"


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
    changes.extend(_anonymous_membership_changes(name, before, after))
    return changes


_Membership = tuple[str, tuple[str, ...]]


def _membership_index(
    groups: dict[str, EmbeddedAggregate], shared: set[str]
) -> dict[str, _Membership]:
    index = {}
    for group in groups.values():
        members = tuple(
            sorted(member.name for member in group.members if member.name in shared)
        )
        for member in members:
            index[member] = (group.kind, members)
    return index


def _anonymous_membership_changes(
    name: str, before: RecordType, after: RecordType
) -> list[Change]:
    """Compare grouping only for members whose grouping both readers observed."""
    if not before.anonymous_aggregates or not after.anonymous_aggregates:
        return []
    old_groups, new_groups = before.anonymous_aggregates, after.anonymous_aggregates
    shared = {m.name for group in old_groups.values() for m in group.members} & {
        m.name for group in new_groups.values() for m in group.members
    }
    old = _membership_index(old_groups, shared)
    new = _membership_index(new_groups, shared)
    changes = []
    for prior in sorted(set(old.values())):
        current = sorted({new[member] for member in prior[1]})
        if current == [prior]:
            continue
        field = prior[1][0]
        changes.append(
            make_change(
                ChangeKind.TYPE_FIELD_TYPE_CHANGED,
                symbol=name,
                field_name=field,
                old=_membership_spelling(prior),
                new="; ".join(map(_membership_spelling, current)),
                description=f"Anonymous aggregate membership changed for {name}::{field}.",
                qualified_name=after.qualified_name or before.qualified_name,
                entity_id=before.entity_id or after.entity_id,
            )
        )
    return changes


def _membership_spelling(group: _Membership) -> str:
    kind, members = group
    return f"{kind} {{ {', '.join(members)} }}"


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
