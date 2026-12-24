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

"""Packed-record detection from the header-recorded layout (``STRUCT_PACKING_CHANGED``).

A record is *packed* when its recorded alignment is below the largest natural
alignment of its members: ``__attribute__((packed))`` and ``#pragma pack(N)``
both lower the alignment this way, and castxml and clang both record that
alignment. ``alignas``/``aligned(N)`` raise alignment and are not packing.

The effective pack value is the record's recorded alignment, in bits, when it
is packed. A record is compared only when every member's natural alignment is
known: a scalar, a pointer or reference, or an array of one of those, on the
LP64 x86_64 model this check runs under. A member of any other kind (a nested
record, a typedef, an enum) makes the record's packing unknown, and an unknown
side yields no finding (T9: recorded as declined, never guessed).

Layout is read through the semantic IR (``entity_layout``), never from
``RecordType`` fields, as ``record_layout.py`` requires; the member types are
the recorded field spellings.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarator_spelling import is_scope_tail
from ..model.dwarf_facts import StructLayout
from ..model.entities import RecordType, TypeField
from ..model.semantic_ir import CanonicalEntity
from ..model.semantic_ir_record_layout import entity_layout
from .declined_comparisons import record_declined
from .record_member_abi import member_abi

__all__ = [
    "member_align_bits",
    "packing_state",
    "proven_packing_rows",
    "record_packing_changes",
]

#: One advanced-DWARF finding: kind, symbol, description, old and new value.
PackingRow = tuple[str, str, str, "str | None", "str | None"]


class LayoutIndex(Protocol):
    """The ``RecordLayoutIndex`` surface this module reads (kept a protocol so
    ``record_layout`` can import this module without a cycle)."""

    @property
    def lp64_x86_64(self) -> bool: ...

    def entity_for(self, record: RecordType) -> CanonicalEntity | None: ...


def member_align_bits(member: TypeField) -> int | None:
    """The member's natural alignment in bits, from its ABI fact.

    ``None`` when the member's fact does not determine one: the caller treats
    that as unknown, never as 8 bits.
    """
    abi = member_abi(member)
    return None if abi is None else abi.align * 8


def _natural_max_bits(fields: list[TypeField]) -> int | None:
    """The largest natural alignment among *fields*, or ``None`` if any is unknown."""
    if not fields:
        return None
    best = 0
    for field_ in fields:
        align = member_align_bits(field_)
        if align is None:
            return None
        best = max(best, align)
    return best


def packing_state(
    index: LayoutIndex, record: RecordType, fields: list[TypeField]
) -> tuple[bool, int] | None:
    """``(packed, pack_bits)`` of *record*, or ``None`` when it cannot be decided.

    ``pack_bits`` is the recorded alignment in bits, and only ``packed`` records
    carry a meaningful pack value; a non-packed record reports ``(False, 0)``.
    """
    _size, align = entity_layout(index.entity_for(record))
    if not align.is_present or align.value is None:
        return None
    natural = _natural_max_bits(fields)
    if natural is None:
        return None
    declared = int(align.value)
    if declared < natural:
        return True, declared
    return False, 0


def record_packing_changes(
    changes: list[Change],
    name: str,
    t_old: RecordType,
    t_new: RecordType,
    old_index: LayoutIndex,
    new_index: LayoutIndex,
) -> None:
    """Append ``STRUCT_PACKING_CHANGED`` for one matched record pair.

    Only when both sides are LP64 x86_64 ELF (the natural-alignment table
    assumes that model) and never for a union. A side whose packing is unknown
    is recorded as declined rather than compared.
    """
    if not (old_index.lp64_x86_64 and new_index.lp64_x86_64):
        return
    if t_old.is_union or t_new.is_union:
        return
    old_state = packing_state(old_index, t_old, t_old.fields)
    new_state = packing_state(new_index, t_new, t_new.fields)
    qualified = t_new.qualified_name or t_old.qualified_name
    if old_state is None or new_state is None:
        if (old_state is None) != (new_state is None):
            record_declined(
                qualified or name,
                "record packing established on one side only",
            )
        return
    if old_state == new_state:
        return
    changes.append(
        make_change(
            ChangeKind.STRUCT_PACKING_CHANGED,
            symbol=name,
            name=name,
            old=_describe(old_state),
            new=_describe(new_state),
            description=(
                f"{name}: record packing changed "
                f"({_describe(old_state)} -> {_describe(new_state)})"
            ),
            qualified_name=qualified,
            entity_id=t_old.entity_id or t_new.entity_id,
        )
    )


def _describe(state: tuple[bool, int]) -> str:
    packed, pack_bits = state
    return f"packed({pack_bits} bits)" if packed else "natural"


def _padded(record: StructLayout) -> bool:
    """Whether the layout shows a byte no member covers.

    DWARF states no alignment, so padding is the only sign of a natural layout:
    ``packed`` leaves none. Behind a member of unknown place or size nothing is
    shown.
    """
    end = 0
    if any(member.byte_offset is None for member in record.fields):
        return False
    for member in sorted(record.fields, key=lambda f: f.byte_offset or 0):
        start = member.byte_offset or 0
        if member.bit_size:
            first = start + member.bit_offset // 8
            last = start + (member.bit_offset + member.bit_size + 7) // 8
        elif member.byte_size is None:
            return start > end
        else:
            first, last = start, start + member.byte_size
        if first > end:
            return True
        end = max(end, last)
    return record.byte_size > end


def proven_packing_rows(
    rows: list[PackingRow],
    old: Mapping[str, StructLayout],
    new: Mapping[str, StructLayout],
) -> list[PackingRow]:
    """*rows* without the packing changes whose "standard" side is a guess.

    The DWARF walk marks a record packed when a member is misaligned. A packed
    record whose members happen to be aligned, such as ``short`` then ``char``,
    looks standard to it, and the reordering of an always-packed record then
    reads as a packing change. Without padding on the unmarked side, or without
    its layout, the fact is unknown and is recorded as declined.
    """

    if not rows:
        return rows

    # Keyed by the last component, which a name shares with all it is a tail of.
    def by_leaf(
        layouts: Mapping[str, StructLayout],
    ) -> dict[str, list[tuple[str, StructLayout]]]:
        index: dict[str, list[tuple[str, StructLayout]]] = {}
        for key, layout in layouts.items():
            index.setdefault(key.rpartition("::")[2], []).append((key, layout))
        return index

    old_index, new_index = by_leaf(old), by_leaf(new)

    def unproven(index: dict[str, list[tuple[str, StructLayout]]], name: str) -> bool:
        found = [
            layout
            for key, layout in index.get(name.rpartition("::")[2], ())
            if is_scope_tail(name, key)
        ]
        # Several records may bear the name. Then all of them have to show it.
        return not found or not all(_padded(layout) for layout in found)

    kept = []
    for row in rows:
        kind, name, _, before, _ = row
        if kind == ChangeKind.STRUCT_PACKING_CHANGED.value and unproven(
            new_index if before == "packed" else old_index, name
        ):
            record_declined(name, "debug layout does not show whether it is packed")
        else:
            kept.append(row)
    return kept
