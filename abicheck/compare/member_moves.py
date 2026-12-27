# SPDX-License-Identifier: Apache-2.0
"""Members that move into, or out of, a nested aggregate at the same offset.

``union { int n; float w; }`` becomes ``union { int n; float w; } u``: the
member is now spelled ``u.n``, a rename. An existing client reads and writes
the bytes it did before.

That holds only when every offset and size involved is known, and when the
moved member provably keeps its type (``member_types``). No producer records
the offsets inside an unnamed struct, where an alignment attribute may move a
member; they count as known when its members leave no room to be anywhere else.
Reserved bytes put into use keep their place too: ``reserved_space`` reads those.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from ..diff_helpers import make_change
from ..model import canonicalize_type_name
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.entities import RecordType, TypeField
from .member_types import (
    Member,
    MemberTypes,
    SameType,
    identities,
    offsets_are_forced,
    room_from,
)
from .record_layout import RecordLayoutIndex

__all__ = ["NO_MOVES", "MemberMoves", "member_move_changes", "member_moves"]


@dataclass(frozen=True)
class MemberMoves:
    """``(old member, new member)`` pairs that share their bytes, and the
    members of each side those pairs account for."""

    renames: tuple[tuple[str, str], ...] = ()
    old: frozenset[str] = frozenset()
    new: frozenset[str] = frozenset()


NO_MOVES = MemberMoves()


def member_moves(
    before: RecordType,
    after: RecordType,
    old_index: RecordLayoutIndex,
    new_index: RecordLayoutIndex,
    types: MemberTypes,
) -> MemberMoves:
    """The moves between one matched pair of complete records."""
    if {f.name for f in before.fields} == {f.name for f in after.fields}:
        return NO_MOVES
    old_names: set[str] = set()
    new_names: set[str] = set()
    renames: list[tuple[str, str]] = []
    into = _Regrouping(before, after, new_index, types.old.bits, types.same)
    for outer, inner, complete in into.moves():
        renames.extend((member, f"{outer}.{member}") for member in inner)
        old_names.update(inner)
        if complete:
            new_names.add(outer)
    out_of = _Regrouping(
        after, before, old_index, types.new.bits, lambda new, old: types.same(old, new)
    )
    for outer, inner, complete in out_of.moves():
        if complete:
            renames.extend((f"{outer}.{member}", member) for member in inner)
            old_names.add(outer)
            new_names.update(inner)
    return MemberMoves(
        tuple(renames),
        frozenset(old_names),
        frozenset(new_names),
    )


def member_move_changes(
    name: str, before: RecordType, after: RecordType, moves: MemberMoves
) -> list[Change]:
    """The findings *moves* states about record *name*."""
    return [
        make_change(
            ChangeKind.FIELD_RENAMED,
            symbol=name,
            name=name,
            old=old,
            new=new,
            qualified_name=after.qualified_name or before.qualified_name,
            entity_id=before.entity_id or after.entity_id,
        )
        for old, new in moves.renames
    ]


# -- members moved into a nested aggregate -----------------------------------


@dataclass(frozen=True)
class _Inner:
    member: Member
    offset: int | None


@dataclass(frozen=True)
class _Regrouping:
    """Members of *flat* that *nested* keeps inside one of its own members."""

    flat: RecordType
    nested: RecordType
    index: RecordLayoutIndex
    #: The size of a member of *flat*, and whether one of *flat* and one of
    #: *nested* provably hold the same type.
    bits: Callable[[Member], int | None]
    same_type: SameType

    def moves(self) -> list[tuple[str, list[str], bool]]:
        """``(the member of nested, the members moved into it, whether it holds
        only those)`` where each keeps its place."""
        flat_names = {f.name for f in self.flat.fields}
        nested_names = {f.name for f in self.nested.fields}
        gone = {f.name: f for f in self.flat.fields if f.name not in nested_names}
        if not gone:
            return []
        out = []
        for outer in self.nested.fields:
            if outer.name in flat_names or outer.offset_bits is None:
                continue
            inner = self._inner_members(outer, outer.offset_bits, list(gone.values()))
            moved = [
                i.member.name
                for i in inner
                if (was := gone.get(i.member.name)) is not None
                and i.offset is not None
                and i.offset == was.offset_bits
                and self.same_type(was, i.member)
            ]
            if not moved:
                continue
            out.append((outer.name, moved, len(moved) == len(inner)))
            for member in moved:
                del gone[member]
        return out

    def _inner_members(
        self, outer: TypeField, start: int, gone: list[TypeField]
    ) -> list[_Inner]:
        shape = (self.nested.embedded_aggregates or {}).get(outer.name)
        if shape is not None:
            offsets = (
                [start] * len(shape.members)
                if shape.kind == "union"
                else self._forced_offsets(start, shape.members, gone)
            )
            return [_Inner(m, o) for m, o in zip(shape.members, offsets, strict=True)]
        named = _record_of(outer, self.index)
        if named is None or named.is_opaque:
            return []
        return [
            _Inner(f, None if f.offset_bits is None else start + f.offset_bits)
            for f in named.fields
        ]

    def _forced_offsets(
        self, start: int, members: Sequence[Member], gone: list[TypeField]
    ) -> list[int | None]:
        """Where the members of an unnamed struct at *start* must be. The first
        one opens the struct; the others are certain only when all of them fill
        the room before the next member. The flat side knows the size of one
        that keeps its type."""
        flat = {f.name: f for f in gone}
        sizes = [
            self.bits(was)
            if (was := flat.get(m.name)) is not None and self.same_type(was, m)
            else self.bits(m)
            for m in members
        ]
        offsets: list[int | None] = [start]
        if not offsets_are_forced(sizes, room_from(start, self.nested)):
            return offsets + [None] * (len(members) - 1)
        for size in sizes[:-1]:
            offsets.append((offsets[-1] or 0) + (size or 0))
        return offsets


def _record_of(member: TypeField, index: RecordLayoutIndex) -> RecordType | None:
    """The record *member* holds by value."""
    spelling = canonicalize_type_name(member.type)
    if any(sign in spelling for sign in "*&[("):
        return None
    resolved = identities(member)
    if resolved:
        return index.records_by_name.get(resolved[0]) if len(resolved) == 1 else None
    return index.records_by_name.get(spelling)
