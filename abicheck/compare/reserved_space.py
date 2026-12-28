# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Reserved bytes of a record put into use, judged by byte extent.

``int reserved[4]`` that becomes ``int timeout; int reserved[3]``, a reserved
function-pointer slot that becomes a real callback, and ``unsigned
reserved:31`` that becomes ``unsigned b:1, reserved:30`` are one edit: bytes
the old header set aside now have another division. No field an old client
uses moves, so the edit is ``USED_RESERVED_FIELD`` and not a removal, a retype
or a move of the reserved field.

Both record tiers (the header tier in ``diff_types``, the debug-layout tier in
:mod:`.type_layout_diff`) describe their fields as :class:`Slot` values and ask
:func:`reserved_space_uses`. A *region* runs from a reserved field to the next
field that is not reserved (or the end of the record). It is accepted only when

* the record is no union and has the same known size and the same alignment (or
  none stated, as in a packed record, and no new field larger than the old ones);
* no other field of either side overlaps the region, and those in it do not
  overlap each other. Members of an anonymous union elsewhere may;
* the field that ends the region starts at the same offset on both sides, and
  whatever precedes the region ends before it;
* the new side fills the region only with reserved fields and added fields of a
  type that is a plain value. A C++ class with a constructor would leave an old
  client's object unconstructed;
* a record small enough for registers keeps every byte of the region general or
  every byte floating. ``{long reserved; double a;}`` that becomes
  ``{double b; double a;}`` moves ``a`` to another register.

Any unknown (an offset, the size, a type the snapshot does not resolve) keeps
the ordinary field findings. What the new bytes *contain* in an object an old
client built is not a layout question; the kind's impact text states it.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from math import prod
from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..diff_types_surface import RESERVED_FIELD
from ..model import canonicalize_type_name
from ..model.abi_fundamental import AbiFundamental, Indirection
from ..model.arithmetic_type_spellings import is_arithmetic_spelling
from ..model.c_array_declarators import fixed_array
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.fact import fact_confirmed_true
from .debug_layout_view import debug_layout_view
from .member_types import INTEGER_BITS, type_abi

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..model.dwarf_facts import FieldInfo, StructLayout
    from ..model.entities import RecordType, TypeField
    from ..model.identity import EntityId
    from ..model.snapshot import AbiSnapshot

__all__ = [
    "ReservedUse",
    "Slot",
    "debug_reserved_uses",
    "header_reserved_uses",
    "reserved_field_rename",
    "reserved_space_uses",
    "used_reserved_changes",
]


@dataclass(frozen=True, slots=True)
class Slot:
    """One field: ``start``/``size`` in bits, ``None`` when unknown."""

    name: str
    type: str
    start: int | None
    size: int | None = None
    #: What the type holds (see :func:`value_classes`); ``None`` when it is not
    #: known to hold plain values only.
    holds: frozenset[str] | None = None

    @property
    def reserved(self) -> bool:
        return RESERVED_FIELD.matches(self.name)


@dataclass(frozen=True, slots=True)
class ReservedUse:
    """One accepted region: the old reserved names and what replaced them."""

    old: tuple[Slot, ...]
    new: tuple[Slot, ...]

    @property
    def retired(self) -> frozenset[str]:
        return frozenset(slot.name for slot in self.old)

    @property
    def filled(self) -> frozenset[str]:
        return frozenset(slot.name for slot in self.new)


def _ordered(slots: Sequence[Slot]) -> list[tuple[int, Slot]] | None:
    """*slots* by offset, or ``None`` when one is unplaced."""
    placed = sorted(
        ((slot.start, slot) for slot in slots if slot.start is not None),
        key=lambda item: item[0],
    )
    if len(placed) != len(slots) or len({s.name for s in slots}) != len(slots):
        return None
    return placed


def _fit(slots: Sequence[Slot], end: int) -> bool:
    """Whether *slots*, in order, lie one behind the other before *end*."""
    limits = [slot.start or 0 for slot in slots[1:]] + [end]
    return all(
        (start := slot.start or 0) < limit and start + (slot.size or 0) <= limit
        for slot, limit in zip(slots, limits)
    )


def _regions(old: list[tuple[int, Slot]]) -> Iterable[tuple[int, int, int]]:
    """``(first, past-last)`` indexes of each run of reserved fields, and its
    start offset."""
    index = 0
    while index < len(old):
        if not old[index][1].reserved:
            index += 1
            continue
        first = index
        while index < len(old) and old[index][1].reserved:
            index += 1
        yield first, index, old[first][0]


def reserved_space_uses(
    old: Sequence[Slot], new: Sequence[Slot], size: int, *, tail_is_private: bool
) -> list[ReservedUse]:
    """Every accepted region of a record of *size* bits on both sides.

    *tail_is_private* says that no other object can occupy the record's tail
    padding, so the last region may extend to the end of the record. Without
    it the fields after the old reserved bytes must be placed inside them.
    """
    old_placed, new_placed = _ordered(old), _ordered(new)
    if old_placed is None or new_placed is None:
        return []
    old_names = {slot.name: slot for slot in old}
    uses: list[ReservedUse] = []
    for first, past, start in _regions(old_placed):
        run = tuple(slot for _, slot in old_placed[first:past])
        end = size
        if past < len(old_placed):
            end, boundary = old_placed[past]
            if (end, boundary.name) not in {(o, s.name) for o, s in new_placed}:
                continue
        elif not tail_is_private:
            last_start, last = old_placed[past - 1]
            if last.size is None:
                continue
            end = last_start + last.size
        if not _fit(run, end) or any(
            o < end and (o >= start or o + (slot.size or 0) > start)
            for o, slot in (*old_placed[:first], *old_placed[past:])
        ):
            continue  # an anonymous union has another member in these bytes
        inside = tuple(slot for o, slot in new_placed if start <= o < end)
        if not inside or not _fit(inside, end) or _same_slots(run, inside):
            continue
        before = [(o, slot) for o, slot in new_placed if o < start]
        if not all(
            _ends_before(placed, start, old_names) or _is_followed(placed, before)
            for placed in before
        ):
            continue
        if past == len(old_placed) and not tail_is_private:
            if any(o >= end for o, _ in new_placed) or any(
                slot.size is None or (slot.start or 0) + slot.size > end
                for slot in inside
            ):
                continue
        if all(
            slot.holds is not None and (slot.reserved or slot.name not in old_names)
            for slot in inside
        ) and (size > _MOST_IN_REGISTERS or _one_class(run + inside)):
            uses.append(ReservedUse(run, inside))
    return uses


def _one_class(slots: tuple[Slot, ...]) -> bool:
    held = {slot.holds for slot in slots}
    return held in ({_GENERAL}, {_FLOATING})


def _same_slots(old: tuple[Slot, ...], new: tuple[Slot, ...]) -> bool:
    """The same names at the same places, and at most another type for a single
    value: a retype of that field, whose bytes nothing took and nothing divided.
    An array of other elements is reserved space divided another way."""
    return [(s.name, s.start) for s in old] == [(s.name, s.start) for s in new] and all(
        a.type == b.type
        or not (_ARRAY_SUFFIX.search(a.type) or _ARRAY_SUFFIX.search(b.type))
        for a, b in zip(old, new, strict=True)
    )


def _ends_before(
    placed: tuple[int, Slot], limit: int, old_names: Mapping[str, Slot]
) -> bool:
    """Whether the field before a region stays out of it: its size says so, or
    it is the field the old side already had there."""
    offset, slot = placed
    if slot.size is not None:
        return offset + slot.size <= limit
    before = old_names.get(slot.name)
    return before is not None and (before.type, before.start) == (
        slot.type,
        slot.start,
    )


def _is_followed(placed: tuple[int, Slot], before: list[tuple[int, Slot]]) -> bool:
    """Whether a field of unknown size is the only one at its offset and another
    of *before* comes behind it, so that it ends there."""
    offset, slot = placed
    offsets = [o for o, _ in before]
    return slot.size is None and offsets.count(offset) == 1 and max(offsets) > offset


# --- what a type is ----------------------------------------------------------

_ARRAY_SUFFIX = re.compile(r"(?:\s*\[\s*[1-9]\d*\s*\])+$")
_ARRAY_OF_POINTERS = re.compile(r"\(\s*\*[^()]*\)")
_TAG = re.compile(r"^(?:struct|union|class|enum)\s+")
_CV = re.compile(r"\b(?:const|volatile)\b")
_MAX_ALIASES = 32
_MAX_NESTING = 16
_GENERAL, _FLOATING = frozenset({"general"}), frozenset({"floating"})
_FLOATING_SPELLINGS = frozenset({"float", "double", "long double"})
#: Bits of eight 16-byte vectors (PowerPC ELFv2); every target passes a larger
#: record in memory.
_MOST_IN_REGISTERS = 1024


def value_classes(
    snapshot: AbiSnapshot | None, spelling: str, depth: int = 0
) -> frozenset[str] | None:
    """The register classes of the scalars in a type whose objects need no
    construction or destruction: an arithmetic type, an enumeration, a pointer,
    a C or trivially copyable record, or an array of these with known bounds.
    ``None`` for any other type."""
    for _ in range(_MAX_ALIASES):
        spelling = _ARRAY_SUFFIX.sub("", spelling.strip())
        if re.search(r"\[\s*0?\s*\]", spelling) or "&" in spelling.split("(")[0]:
            return None
        if _ARRAY_OF_POINTERS.search(spelling):
            return _GENERAL
        name = " ".join(_CV.sub(" ", spelling).split())
        if name.endswith("*"):
            return _GENERAL
        if is_arithmetic_spelling(name):
            return _FLOATING if name in _FLOATING_SPELLINGS else _GENERAL
        if snapshot is None:
            return None
        bare = _TAG.sub("", name)
        target = snapshot.declarations.typedefs.get(name)
        if target is not None and _TAG.sub("", target) != bare:
            spelling = target
            continue
        if any(bare in (e.name, e.qualified_name) for e in snapshot.declarations.enums):
            return _GENERAL
        record = snapshot.type_by_name(bare)
        return None if record is None else _record_classes(snapshot, record, depth)
    return None


def _record_classes(
    snapshot: AbiSnapshot, record: RecordType, depth: int
) -> frozenset[str] | None:
    if (
        depth > _MAX_NESTING
        or record.is_opaque
        or not record.fields
        or not (
            snapshot.language_profile == "c"
            or fact_confirmed_true(record.is_trivially_copyable_fact)
        )
    ):
        return None
    held: frozenset[str] = frozenset()
    for member in record.fields:
        classes = value_classes(snapshot, member.type, depth + 1)
        if classes is None:
            return None
        held |= classes
    return held


# --- the header tier -----------------------------------------------------------


def header_reserved_uses(
    old: RecordType,
    new: RecordType,
    snapshots: tuple[AbiSnapshot, AbiSnapshot] | None,
) -> list[ReservedUse]:
    """The accepted regions of one matched header-tier record pair."""
    if (
        old.is_union
        or new.is_union
        or not old.size_bits
        or old.size_bits != new.size_bits
        or old.alignment_bits != new.alignment_bits
        or not any(RESERVED_FIELD.matches(f.name) for f in old.fields)
        or old.fields == new.fields
    ):
        return []
    old_snap, new_snap = snapshots or (None, None)
    pointer = _pointer_bits((*old.fields, *new.fields))
    old_slots = _header_slots(old, old_snap, pointer)
    new_slots = _header_slots(new, new_snap, pointer)
    uses = reserved_space_uses(
        old_slots,
        new_slots,
        old.size_bits,
        tail_is_private=_tail_is_private(old, new, snapshots),
    )
    if old.alignment_bits is not None:
        return uses
    before, after = (
        [
            (slot, _scalar_bits(f, slot, pointer), f.is_bitfield)
            for f, slot in zip(fields, slots, strict=True)
        ]
        for fields, slots in ((old.fields, old_slots), (new.fields, new_slots))
    )
    return _within_alignment(uses, before, after, old.size_bits)


#: A field, the bits of the scalar it (or one of its elements) holds, and
#: whether it is a bit-field.
_Held = tuple[Slot, "int | None", bool]


def _within_alignment(
    uses: list[ReservedUse], old: list[_Held], new: list[_Held], size: int
) -> list[ReservedUse]:
    """The uses that cannot raise an alignment neither side states, as in a
    packed record.

    No alignment of a scalar decreases as its size grows, so a new field no
    larger than the largest old scalar cannot raise it. An old bit-field bounds
    new bit-fields only: a packed one has no alignment of its own. A record
    that registers can hold goes to memory once a field of it is misaligned, so
    both sides must have such a field or neither.
    """
    if size <= _MOST_IN_REGISTERS and _is_misaligned(old) != _is_misaligned(new):
        return []
    widest = max((bits or 1 for _, bits, is_bits in old if not is_bits), default=1)
    any_widest = max((bits or 1 for _, bits, _ in old), default=1)
    known = {(slot.name, slot.type) for slot, _, _ in old}
    fits = {
        slot.name
        for slot, bits, is_bits in new
        if (slot.name, slot.type) in known
        or (bits is not None and bits <= (any_widest if is_bits else widest))
    }
    return [use for use in uses if use.filled <= fits]


def _is_misaligned(held: list[_Held]) -> bool:
    return any(
        bits and slot.start is not None and slot.start % bits
        for slot, bits, is_bits in held
        if not is_bits
    )


def _pointer_bits(members: Iterable[TypeField]) -> int | None:
    """The width of a pointer, where a member of the record shows it."""
    widths = {
        fact.size * 8
        for member in members
        if (fact := type_abi(member)) is not None
        and fact.indirection is Indirection.POINTER
    }
    return widths.pop() if len(widths) == 1 else None


def _scalar_bits(member: TypeField, slot: Slot, pointer: int | None) -> int | None:
    """The size of the scalar *member* (or one element of an array) holds."""
    if (array := fixed_array(member.type)) is not None and array[1]:
        bits = _member_bits(member, pointer)
        return None if bits is None else bits // array[1]
    if (fact := type_abi(member)) is not None:
        return fact.size * 8
    if "*" in member.type and "[" not in member.type:
        return slot.size
    return INTEGER_BITS.get(canonicalize_type_name(member.type))


def _member_bits(member: TypeField, pointer: int | None) -> int | None:
    """The size the producer or the spelling states for *member*."""
    if (fact := type_abi(member)) is not None:
        return fact.size * 8
    if (array := fixed_array(member.type)) is None:
        return None
    element, count = array
    bits = (
        pointer if "*" in element else INTEGER_BITS.get(canonicalize_type_name(element))
    )
    return None if bits is None else bits * count


def _header_slots(
    record: RecordType, snapshot: AbiSnapshot | None, pointer: int | None
) -> list[Slot]:
    """The debug layout of the same record states each member's size at the same
    offset. Without it the type of the member may."""
    sizes: dict[tuple[str, int | None], int | None] = {}
    if snapshot is not None:
        sizes = {
            (f.name, f.offset_bits): _member_bits(f, pointer) for f in record.fields
        }
        structs = debug_layout_view(snapshot).layout.structs
        layout = structs.get(record.qualified_name or record.name)
        if layout is not None and layout.byte_size * 8 == record.size_bits:
            for member in layout.fields:
                slot = _debug_slot(member, None)
                if slot.size is not None:
                    sizes[slot.name, slot.start] = slot.size
    return [
        Slot(
            field.name,
            field.type,
            field.offset_bits,
            field.bitfield_bits
            if field.is_bitfield
            else sizes.get((field.name, field.offset_bits)),
            _held_classes(type_abi(field), snapshot, field.type),
        )
        for field in record.fields
    ]


def _tail_is_private(
    old: RecordType, new: RecordType, snapshots: tuple[AbiSnapshot, AbiSnapshot] | None
) -> bool:
    """A C++ class derived from this record, or a ``[[no_unique_address]]``
    member of its type, may use the tail padding. It does not when both sides
    state the same data size, or in C."""
    if old.data_size_bits is not None or new.data_size_bits is not None:
        return old.data_size_bits == new.data_size_bits
    return snapshots is not None and all(s.language_profile == "c" for s in snapshots)


# --- the debug-layout tier -------------------------------------------------------


def debug_reserved_uses(
    old: StructLayout,
    new: StructLayout,
    snapshots: tuple[AbiSnapshot, AbiSnapshot] | None,
) -> list[ReservedUse]:
    """The accepted regions of one matched debug-layout record pair.

    DWARF states a record's alignment only when the source did. Otherwise it is
    bounded (:func:`_within_alignment`).
    """
    if (
        old.is_union
        or new.is_union
        or not old.byte_size
        or old.byte_size != new.byte_size
        or old.alignment != new.alignment
        or not any(RESERVED_FIELD.matches(f.name) for f in old.fields)
    ):
        return []
    old_snap, new_snap = snapshots or (None, None)
    old_slots = [_debug_slot(f, old_snap) for f in old.fields]
    new_slots = [_debug_slot(f, new_snap) for f in new.fields]
    size = old.byte_size * 8
    uses = reserved_space_uses(old_slots, new_slots, size, tail_is_private=False)
    if old.alignment:
        return uses
    before, after = (
        [
            (slot, (_scalar_bytes(f, snap) or 0) * 8 or None, bool(f.bit_size))
            for f, slot in zip(fields, slots, strict=True)
        ]
        for fields, slots, snap in (
            (old.fields, old_slots, old_snap),
            (new.fields, new_slots, new_snap),
        )
    )
    return _within_alignment(uses, before, after, size)


def _debug_slot(field: FieldInfo, snapshot: AbiSnapshot | None) -> Slot:
    start = size = None
    if field.byte_offset is not None:
        start = field.byte_offset * 8 + (field.bit_offset if field.bit_size else 0)
    if field.bit_size:
        size = field.bit_size
    elif field.byte_size is not None:
        size = field.byte_size * 8
    return Slot(
        field.name,
        field.type_name,
        start,
        size,
        _held_classes(field.type_abi_fact, snapshot, field.type_name),
    )


def _held_classes(
    fact: AbiFundamental | None, snapshot: AbiSnapshot | None, spelling: str
) -> frozenset[str] | None:
    """:func:`value_classes`, from the producer's own answer where it has one."""
    if fact is None:
        return value_classes(snapshot, spelling)
    if fact.lanes or fact.encoding.is_complex:
        return None
    if fact.indirection not in (Indirection.NONE, Indirection.POINTER):
        return None  # an old client's object leaves a reference unbound
    return _FLOATING if fact.encoding.is_float else _GENERAL


def _scalar_bytes(field: FieldInfo, snapshot: AbiSnapshot | None) -> int | None:
    """Size of the scalar a field (or each element of an array field) holds."""
    if field.type_abi_fact is not None:
        return field.type_abi_fact.size
    if field.byte_size is None:
        return None
    spelling = field.type_name
    if snapshot is not None:
        spelling = _resolved(snapshot, spelling)
        bare = _TAG.sub("", " ".join(_CV.sub(" ", spelling.split("[")[0]).split()))
        if "*" not in spelling and snapshot.type_by_name(bare) is not None:
            return None
    bounds = _ARRAY_SUFFIX.search(spelling)
    count = prod(int(n) for n in re.findall(r"\d+", bounds[0])) if bounds else 1
    return None if field.byte_size % count else field.byte_size // count


def _resolved(snapshot: AbiSnapshot, spelling: str) -> str:
    """*spelling* with its own typedef chain followed, keeping array bounds."""
    for _ in range(_MAX_ALIASES):
        match = _ARRAY_SUFFIX.search(spelling)
        base = spelling[: match.start()] if match else spelling
        target = snapshot.declarations.typedefs.get(
            " ".join(_CV.sub(" ", base).split())
        )
        if target is None or target == base or "(" in target:
            return target if target and "(" in target and match is None else spelling
        spelling = target + (match[0] if match else "")
    return spelling


# --- findings --------------------------------------------------------------------


def used_reserved_changes(
    record: str,
    uses: Sequence[ReservedUse],
    *,
    entity_id: EntityId | None = None,
    qualified_name: str | None = None,
) -> list[Change]:
    """One ``USED_RESERVED_FIELD`` per field that took reserved bytes, or one
    for a region that was only divided differently and stays reserved."""
    changes: list[Change] = []
    for use in uses:
        taken = [slot for slot in use.new if not slot.reserved]
        for slot in taken:
            changes.append(
                make_change(
                    ChangeKind.USED_RESERVED_FIELD,
                    symbol=record,
                    name=record,
                    old=_holder(use, slot),
                    new=slot.name,
                    qualified_name=qualified_name,
                    entity_id=entity_id,
                )
            )
        if not taken:
            old, new = (
                ", ".join(f"{slot.name} ({slot.type})" for slot in slots)
                for slots in (use.old, use.new)
            )
            changes.append(
                make_change(
                    ChangeKind.USED_RESERVED_FIELD,
                    symbol=record,
                    description=(
                        f"Reserved space divided differently, still reserved: "
                        f"{record}::{old} → {new}"
                    ),
                    old_value=old,
                    new_value=new,
                    qualified_name=qualified_name,
                    entity_id=entity_id,
                )
            )
    return changes


def _holder(use: ReservedUse, slot: Slot) -> str:
    """The old reserved field *slot* starts in."""
    holder = use.old[0]
    for candidate in use.old:
        if (candidate.start or 0) <= (slot.start or 0):
            holder = candidate
    return holder.name


def reserved_field_rename(
    f_old: TypeField,
    record: str,
    added_by_offset: Mapping[int, list[TypeField]],
    added_by_type: Mapping[str, list[TypeField]],
    taken: Collection[str],
    *,
    entity_id: EntityId | None = None,
) -> tuple[str, Change] | None:
    """A removed reserved field whose exact slot a real field of the same type
    took, as ``(new name, change)``. It needs no layout of the whole record, so
    it also serves records the extent rule declines.

    *taken* names added fields an earlier match consumed: distinct added fields
    can share an offset (overlapping anonymous-union members), and two removed
    fields must not claim the same one. A field without an offset is matched by
    its type alone.
    """
    if not RESERVED_FIELD.matches(f_old.name):
        return None
    if f_old.offset_bits is not None:
        candidates = added_by_offset.get(f_old.offset_bits, [])
    else:
        candidates = added_by_type.get(f_old.type, [])
    for candidate in candidates:
        if (
            candidate.name in taken
            or candidate.type != f_old.type
            or RESERVED_FIELD.matches(candidate.name)
        ):
            continue
        return candidate.name, make_change(
            ChangeKind.USED_RESERVED_FIELD,
            symbol=record,
            name=record,
            old=f_old.name,
            new=candidate.name,
            entity_id=entity_id,
        )
    return None
