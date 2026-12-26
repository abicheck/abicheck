# SPDX-License-Identifier: Apache-2.0
"""Compare unnamed aggregates used by named fields or injecting members."""

from ..diff_helpers import (
    _field_type_genuinely_changed,
    make_change,
)
from ..model.aggregate_spelling import (
    aggregate_spelling,
    is_anonymous_member,
    parse_aggregate,
)
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Variable
from ..model.entities import EmbeddedAggregate, RecordType
from ..model.identity import EntityId
from ..name_classification import canonicalize_type_name
from .member_renames import Slot, member_renames, rename_change
from .member_types import MemberTypes, same_spelling
from .nameless_spelling import same_unread_type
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
    members = _Members(name, before, after, types)
    for field in sorted(old_shapes.keys() & new_shapes.keys()):
        members.compare(field, old_shapes[field], new_shapes[field])
    return members.changes


def shape_changes(
    name: str,
    old: EmbeddedAggregate,
    new: EmbeddedAggregate,
    entity_id: EntityId | None = None,
) -> list[Change]:
    """What differs in the unnamed record that only *name* declares."""
    owner = RecordType(name=name, kind=old.kind, entity_id=entity_id)
    members = _Members(name, owner, owner)
    members.compare("", old, new)
    return members.changes


def same_shape(old: EmbeddedAggregate, new: EmbeddedAggregate) -> bool:
    """Whether two unnamed records declare the same members in the same order."""
    return not shape_changes("", old, new)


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


def _slots(aggregate: EmbeddedAggregate) -> list[Slot]:
    return [
        (m.name, (canonicalize_type_name(m.type), m.bitfield_bits))
        for m in aggregate.members
    ]


class _Members:
    """The differences between the unnamed records of one pair of records.

    Without *types* the two are compared as the types they are, not as members
    of a record that a client initializes."""

    def __init__(
        self,
        name: str,
        before: RecordType,
        after: RecordType,
        types: MemberTypes | None = None,
    ) -> None:
        self._name = name
        self._records = before, after
        self._types = types
        self._qualified_name = after.qualified_name or before.qualified_name
        self._entity_id = before.entity_id or after.entity_id
        self.changes: list[Change] = []

    def _report(
        self, kind: ChangeKind, path: str, old: str | None, new: str | None
    ) -> None:
        self.changes.append(
            make_change(
                kind,
                symbol=self._name,
                name=self._name,
                detail=path,
                field_name=path,
                old=old,
                new=new,
                qualified_name=self._qualified_name,
                entity_id=self._entity_id,
            )
        )

    def compare(
        self, path: str, old: EmbeddedAggregate, new: EmbeddedAggregate
    ) -> None:
        """*path* names the member these are the types of."""
        if old.kind == new.kind:
            self._compare_members(path, old, new)
        if old.kind == new.kind == "union" and self._types is not None:
            self.changes.extend(
                first_alternative_finding(
                    self._name,
                    f"{self._name}::{path}",
                    old.members,
                    new.members,
                    *self._records,
                    self._types.same,
                )
            )
        if old.kind != new.kind or _reordered(old, new):
            self._report(
                ChangeKind.TYPE_FIELD_TYPE_CHANGED,
                path,
                aggregate_spelling(old),
                aggregate_spelling(new),
            )

    def _renames(
        self, old: EmbeddedAggregate, new: EmbeddedAggregate
    ) -> dict[str, str]:
        is_union = old.kind == "union"
        if self._types is not None and is_union:
            return renamed_alternatives(old.members, new.members, self._types.same)
        pairs = member_renames(_slots(old), _slots(new), is_union=is_union)
        if self._types is None:
            return pairs
        prior = {member.name: member for member in old.members}
        current = {member.name: member for member in new.members}
        return {
            before: after
            for before, after in pairs.items()
            if self._types.same(prior[before], current[after])
        }

    def _compare_members(
        self, path: str, old: EmbeddedAggregate, new: EmbeddedAggregate
    ) -> None:
        is_union = old.kind == "union"
        prior = {member.name: member for member in old.members}
        current = {member.name: member for member in new.members}
        renames = self._renames(old, new)
        prefix = f"{path}." if path else ""
        for member, earlier in prior.items():
            own_path = path if is_anonymous_member(member) else prefix + member
            later = current.get(member)
            if member in renames:
                self.changes.append(
                    rename_change(
                        self._name,
                        member,
                        renames[member],
                        path=prefix,
                        qualified_name=self._qualified_name,
                        entity_id=self._entity_id,
                    )
                )
                continue
            if later is None:
                self._report(
                    ChangeKind.UNION_FIELD_REMOVED
                    if is_union
                    else ChangeKind.TYPE_FIELD_REMOVED,
                    own_path,
                    earlier.type,
                    None,
                )
                continue
            self._compare_types(own_path, earlier.type, later.type, is_union)
            if earlier.bitfield_bits != later.bitfield_bits:
                self._report(
                    ChangeKind.FIELD_BITFIELD_CHANGED,
                    own_path,
                    f"bits={earlier.bitfield_bits}",
                    f"bits={later.bitfield_bits}",
                )
        taken = set(renames.values())
        for member, later in current.items():
            if member not in prior and member not in taken:
                self._report(
                    ChangeKind.UNION_FIELD_ADDED
                    if is_union
                    else ChangeKind.TYPE_FIELD_ADDED,
                    path if is_anonymous_member(member) else prefix + member,
                    None,
                    later.type,
                )

    def _compare_types(self, path: str, old: str, new: str, in_union: bool) -> None:
        if not _member_type_changed(old, new) or same_unread_type(old, new):
            return
        before, after = parse_aggregate(old), parse_aggregate(new)
        if before is not None and after is not None and before[1] == after[1]:
            # The type is a record both sides wrote out: say what differs in it.
            self.compare(path, before[0], after[0])
            return
        self._report(
            ChangeKind.UNION_FIELD_TYPE_CHANGED
            if in_union
            else ChangeKind.TYPE_FIELD_TYPE_CHANGED,
            path,
            old,
            new,
        )
