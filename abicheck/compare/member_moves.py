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

Both answer only when every offset and size involved is known.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ..diff_helpers import make_change
from ..diff_types_surface import RESERVED_FIELD
from ..model import canonicalize_type_name
from ..model.abi_fundamental import (
    AbiFundamental,
    Indirection,
    RegisterClass,
    register_class,
)
from ..model.c_array_declarators import fixed_array
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.entities import RecordType, TypeField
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
    for outer, inner, complete in _regrouped(before, after, new_index):
        renames.extend((member, f"{outer}.{member}") for member in inner)
        old_names.update(inner)
        if complete:
            new_names.add(outer)
    for outer, inner, complete in _regrouped(after, before, old_index):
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


#: The widths C and C++ fix, or every supported target agrees on.
_FIXED_BITS = {
    "char": 8,
    "signed char": 8,
    "unsigned char": 8,
    "int8_t": 8,
    "uint8_t": 8,
    "short": 16,
    "unsigned short": 16,
    "int16_t": 16,
    "uint16_t": 16,
    "int": 32,
    "unsigned int": 32,
    "int32_t": 32,
    "uint32_t": 32,
    "long long": 64,
    "unsigned long long": 64,
    "int64_t": 64,
    "uint64_t": 64,
}


def _fact(member: TypeField) -> AbiFundamental | None:
    fact = member.type_abi_fact
    return fact.value if fact is not None and fact.is_present else None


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
    fact = _fact(member)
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
            else _FIXED_BITS.get(canonicalize_type_name(element))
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
        if (fact := _fact(member)) is not None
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
    name: str
    type: str
    bits: int | None
    offset: int | None


def _regrouped(
    flat: RecordType, nested: RecordType, index: RecordLayoutIndex
) -> list[tuple[str, list[str], bool]]:
    """Members of *flat* that *nested* keeps at the same place inside one of
    its own members: ``(that member, the moved members, whether it holds only
    those)``."""
    flat_names = {f.name for f in flat.fields}
    nested_names = {f.name for f in nested.fields}
    gone = {f.name: f for f in flat.fields if f.name not in nested_names}
    if not gone:
        return []
    out = []
    for outer in nested.fields:
        if outer.name in flat_names or outer.offset_bits is None:
            continue
        inner = _inner_members(nested, outer, index)
        moved = [m.name for m in inner if m.name in gone and _same(gone[m.name], m)]
        if not moved:
            continue
        if any(m.offset is None for m in inner) and not _same_run(
            flat, moved, inner, outer.offset_bits
        ):
            continue
        out.append((outer.name, moved, len(moved) == len(inner)))
        for member in moved:
            del gone[member]
    return out


def _inner_members(
    record: RecordType, outer: TypeField, index: RecordLayoutIndex
) -> list[_Inner]:
    start = outer.offset_bits
    assert start is not None
    shape = (record.embedded_aggregates or {}).get(outer.name)
    if shape is not None:
        return [
            _Inner(
                m.name,
                m.type,
                m.bitfield_bits,
                # The producers record no offsets for an unnamed struct.
                start if shape.kind == "union" or i == 0 else None,
            )
            for i, m in enumerate(shape.members)
        ]
    named = index.records_by_name.get(canonicalize_type_name(outer.type))
    if named is None or named.is_opaque:
        return []
    return [
        _Inner(f.name, f.type, f.bitfield_bits, start + f.offset_bits)
        for f in named.fields
        if f.offset_bits is not None
    ]


def _same(flat: TypeField, inner: _Inner) -> bool:
    return (
        canonicalize_type_name(flat.type) == canonicalize_type_name(inner.type)
        and flat.bitfield_bits == inner.bits
        and (inner.offset is None or inner.offset == flat.offset_bits)
    )


def _same_run(
    flat: RecordType, moved: list[str], inner: list[_Inner], start: int
) -> bool:
    """Whether *inner* is exactly a run of consecutive members of *flat* that
    began where the nested struct begins, so each keeps its offset."""
    names = [f.name for f in flat.fields]
    if moved != [m.name for m in inner]:
        return False
    first = names.index(moved[0])
    return (
        names[first : first + len(moved)] == moved
        and flat.fields[first].offset_bits == start
    )
