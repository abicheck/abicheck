# SPDX-License-Identifier: Apache-2.0
"""Members that keep their bytes while the declaration around them changes.

Two edits remove a member name, or change a member's type, without changing
what an existing client reads or writes:

* reserved storage put to use: ``void *reserved[4]`` becomes ``int (*stop)(int);
  void *reserved[3]``. Old clients left those bytes alone, so what matters is
  that the new members lie inside them, not that the types are spelled alike;
* a member that moves into, or out of, a nested aggregate at the same offset:
  ``union { int n; float w; }`` becomes ``union { int n; float w; } u``. The
  member is now spelled ``u.n``: a rename.

Both answer only when every offset and size involved is known, and the second
only when the moved member provably keeps its type (``member_types``). No
producer records the offsets inside an unnamed struct, where an alignment
attribute may move a member; they count as known when its members leave no
room to be anywhere else.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from ..diff_helpers import make_change
from ..diff_types_surface import RESERVED_FIELD
from ..model import canonicalize_type_name
from ..model.abi_fundamental import Indirection, RegisterClass, register_class
from ..model.c_array_declarators import fixed_array
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.entities import RecordType, TypeField
from .member_types import (
    INTEGER_BITS,
    Member,
    MemberTypes,
    SameType,
    identities,
    offsets_are_forced,
    room_from,
    type_abi,
)
from .record_layout import RecordLayoutIndex

__all__ = ["NO_MOVES", "MemberMoves", "member_move_changes", "member_moves"]


@dataclass(frozen=True)
class MemberMoves:
    """``(old member, new member)`` pairs that share their bytes, and the
    members of each side those pairs account for."""

    reserved_uses: tuple[tuple[str, str], ...] = ()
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
    if {f.name for f in before.fields} == {f.name for f in after.fields} and not any(
        RESERVED_FIELD.matches(f.name) for f in before.fields
    ):
        return NO_MOVES
    old_names: set[str] = set()
    new_names: set[str] = set()
    reserved_uses: list[tuple[str, str]] = []
    renames: list[tuple[str, str]] = []
    lp64 = old_index.lp64_x86_64 and new_index.lp64_x86_64
    for reserved, used, rest in _reserved_uses(before, after, lp64):
        old_names.add(reserved)
        new_names.update(used, rest)
        reserved_uses.extend((reserved, member) for member in used)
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
        tuple(reserved_uses),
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
            kind,
            symbol=name,
            name=name,
            old=old,
            new=new,
            qualified_name=after.qualified_name or before.qualified_name,
            entity_id=before.entity_id or after.entity_id,
        )
        for kind, pairs in (
            (ChangeKind.USED_RESERVED_FIELD, moves.reserved_uses),
            (ChangeKind.FIELD_RENAMED, moves.renames),
        )
        for old, new in pairs
    ]


# -- reserved storage --------------------------------------------------------


@dataclass(frozen=True)
class _Slot:
    """The bits a member occupies, when it is passed like an integer."""

    name: str
    type: str
    start: int
    end: int


def _integer_slots(
    record: RecordType, pointer_bits: int | None
) -> dict[str, _Slot | None]:
    """Each member's slot. ``None``: its size is unknown, or it travels in a
    floating-point register, so using it could move how the record is passed."""
    return {f.name: _integer_slot(f, pointer_bits) for f in record.fields}


def _integer_slot(member: TypeField, pointer_bits: int | None) -> _Slot | None:
    if member.offset_bits is None:
        return None
    bits: int | None = None
    fact = type_abi(member)
    if member.is_bitfield:
        bits = member.bitfield_bits
    elif fact is not None:
        if register_class(fact) in (RegisterClass.INTEGER, RegisterClass.BOOLEAN):
            bits = fact.size * 8
    elif (array := fixed_array(member.type)) is not None:
        element, count = array
        width = (
            pointer_bits
            if "*" in element
            else INTEGER_BITS.get(canonicalize_type_name(element))
        )
        bits = width * count if width is not None else None
    if not bits:
        return None
    start = member.offset_bits
    return _Slot(member.name, member.type, start, start + bits)


def _pointer_bits(records: Iterable[RecordType], *, lp64: bool) -> int | None:
    if lp64:
        return 64
    widths = {
        fact.size * 8
        for record in records
        for member in record.fields
        if (fact := type_abi(member)) is not None
        and fact.indirection is Indirection.POINTER
    }
    return widths.pop() if len(widths) == 1 else None


def _reserved_uses(
    before: RecordType, after: RecordType, lp64: bool
) -> list[tuple[str, list[str], list[str]]]:
    """``(reserved member, members now using it, what is still reserved)``."""
    reserved_names = [f.name for f in before.fields if RESERVED_FIELD.matches(f.name)]
    if not reserved_names:
        return []
    pointer_bits = _pointer_bits((before, after), lp64=lp64)
    old, new = (_integer_slots(r, pointer_bits) for r in (before, after))
    out = []
    for name in reserved_names:
        store = old[name]
        if store is None or new.get(name) == store:
            continue
        used: list[str] = []
        rest: list[str] = []
        for member in after.fields:
            start = member.offset_bits
            if start is None:
                break
            slot = new[member.name]
            inside = store.start <= start < store.end
            if not inside:
                # A member that starts before the storage may still run into it.
                if (
                    start < store.start
                    and member.name not in old
                    and (slot is None or slot.end > store.start)
                ):
                    break
                continue
            still_reserved = RESERVED_FIELD.matches(member.name)
            if (
                slot is None
                or slot.end > store.end
                or (member.name in old and member.name != name)
            ):
                break
            (rest if still_reserved else used).append(member.name)
        else:
            # The rest of the reserved member must not have left its storage.
            left = new.get(name)
            if used and (
                name not in new
                or (left is not None and store.start <= left.start < store.end)
            ):
                out.append((name, used, rest))
    return out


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
