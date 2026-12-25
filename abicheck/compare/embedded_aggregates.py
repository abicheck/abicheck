# SPDX-License-Identifier: Apache-2.0
"""Compare unnamed aggregates used by named fields or injecting members."""

from ..diff_helpers import _field_type_genuinely_changed, make_change
from ..model.aggregate_spelling import aggregate_spelling
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Variable
from ..model.entities import EmbeddedAggregate, RecordType
from .member_types import MemberTypes, same_spelling
from .unions import first_alternative_finding, renamed_alternatives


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
            old=aggregate_spelling(old),
            new=aggregate_spelling(new),
            description=f"Member declarations changed in the unnamed aggregate of {before.name}.",
        )
    ]


def embedded_aggregate_changes(
    name: str, before: RecordType, after: RecordType, types: MemberTypes
) -> list[Change]:
    """A missing shape on an older snapshot is unknown."""
    old_shapes = before.embedded_aggregates or {}
    new_shapes = after.embedded_aggregates or {}
    changes: list[Change] = []
    for field in sorted(old_shapes.keys() & new_shapes.keys()):
        old, new = old_shapes[field], new_shapes[field]
        if old.kind == new.kind:
            changes.extend(
                _compare_members(name, field, old, new, before, after, types)
            )
        if old.kind == new.kind == "union":
            changes.extend(
                first_alternative_finding(
                    name,
                    f"{name}::{field}",
                    old.members,
                    new.members,
                    before,
                    after,
                    types.same,
                )
            )
        if old.kind != new.kind or _reordered(old, new):
            changes.append(
                make_change(
                    ChangeKind.TYPE_FIELD_TYPE_CHANGED,
                    symbol=name,
                    detail=field,
                    field_name=field,
                    old=aggregate_spelling(old),
                    new=aggregate_spelling(new),
                    qualified_name=after.qualified_name or before.qualified_name,
                    entity_id=before.entity_id or after.entity_id,
                )
            )
    return changes


def _reordered(old: EmbeddedAggregate, new: EmbeddedAggregate) -> bool:
    """Whether members both sides have trade places. A union has no order."""
    if old.kind == "union":
        return False
    before = [member.name for member in old.members]
    after = [member.name for member in new.members]
    shared = set(before) & set(after)
    return [n for n in before if n in shared] != [n for n in after if n in shared]


_Membership = tuple[str, tuple[str, ...]]
_MembershipPath = tuple[_Membership, ...]


def _membership_index(
    groups: dict[str, EmbeddedAggregate], shared: set[str]
) -> dict[str, _MembershipPath]:
    index: dict[str, list[_Membership]] = {}
    for key in sorted(groups, key=lambda key: (key.count("/"), key)):
        group = groups[key]
        members = tuple(
            sorted(member.name for member in group.members if member.name in shared)
        )
        for member in members:
            index.setdefault(member, []).append((group.kind, members))
    return {name: tuple(path) for name, path in index.items()}


def anonymous_membership_changes(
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
    leaves_by_path: dict[_MembershipPath, list[str]] = {}
    for member, path in old.items():
        leaves_by_path.setdefault(path, []).append(member)
    changes = []
    for key in sorted(old_groups.keys() & new_groups.keys()):
        left, right = old_groups[key], new_groups[key]
        if left.kind == right.kind == "union":
            changes.extend(
                first_alternative_finding(
                    name,
                    f"the unnamed union in {name}",
                    left.members,
                    right.members,
                    before,
                    after,
                    same_spelling,
                )
            )
    for prior, members in sorted(leaves_by_path.items()):
        current = sorted({new[member] for member in members})
        if current == [prior]:
            continue
        field = min(members)
        changes.append(
            make_change(
                ChangeKind.ANON_FIELD_CHANGED,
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


def _membership_spelling(path: _MembershipPath) -> str:
    return " > ".join(f"{kind} {{ {', '.join(members)} }}" for kind, members in path)


def _member_type_changed(old: str, new: str) -> bool:
    if "{" in old and "{" in new and old.split()[0] != new.split()[0]:
        return True  # ``struct { int a; }`` against ``union { int a; }``
    return _field_type_genuinely_changed(old, new, cv_facts_reliable=True)


def _compare_members(
    name: str,
    field: str,
    old: EmbeddedAggregate,
    new: EmbeddedAggregate,
    before: RecordType,
    after: RecordType,
    types: MemberTypes,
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
    renames = (
        renamed_alternatives(old.members, new.members, types.same)
        if old.kind == "union"
        else {}
    )
    for member, renamed in renames.items():
        prior.pop(member)
        current.pop(renamed)
        changes.append(
            make_change(
                ChangeKind.FIELD_RENAMED,
                symbol=name,
                name=name,
                old=f"{field}.{member}",
                new=f"{field}.{renamed}",
                qualified_name=after.qualified_name or before.qualified_name,
                entity_id=before.entity_id or after.entity_id,
            )
        )
    for member, earlier in prior.items():
        later = current.get(member)
        if later is None:
            changes.append(emit(removed, member, earlier.type, None))
            continue
        if _member_type_changed(earlier.type, later.type):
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
