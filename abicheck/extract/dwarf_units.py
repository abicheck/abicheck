# SPDX-License-Identifier: Apache-2.0
"""Unit headers and DWARF-package indexes, read from raw section bytes.

pyelftools has no parser for a DWARF 4 type unit inside an addressable
stream, for the ``.debug_cu_index``/``.debug_tu_index`` of a DWARF package or
for a split unit. These readers cover them for
:mod:`abicheck.extract.dwarf_linked`. A malformed header raises ``ValueError``
(or ``IndexError``); it is never skipped silently.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

UT_COMPILE, UT_TYPE, UT_PARTIAL, UT_SKELETON, UT_SPLIT_COMPILE, UT_SPLIT_TYPE = range(
    1, 7
)
UNIT_TYPE_NAMES = {
    UT_COMPILE: "DW_UT_compile",
    UT_TYPE: "DW_UT_type",
    UT_PARTIAL: "DW_UT_partial",
    UT_SKELETON: "DW_UT_skeleton",
    UT_SPLIT_COMPILE: "DW_UT_split_compile",
    UT_SPLIT_TYPE: "DW_UT_split_type",
}
TYPE_UNITS = frozenset({UT_TYPE, UT_SPLIT_TYPE})

# DW_SECT_* columns of a package index (GNU version 2 and DWARF 5 agree here).
SECT_INFO, SECT_TYPES, SECT_ABBREV, SECT_LINE, SECT_STR_OFFSETS = 1, 2, 3, 4, 6


@dataclass(frozen=True)
class UnitHeader:
    """One unit header; offsets are relative to the bytes it was read from."""

    offset: int
    unit_length: int
    end: int
    version: int
    unit_type: int
    offset_size: int
    address_size: int
    abbrev_offset: int
    die_offset: int
    #: A type unit's signature, or a skeleton/split unit's dwo id (DWARF 5).
    signature: int | None = None
    #: Unit-relative offset of a type unit's type DIE.
    type_offset: int | None = None


def read_units(
    data: bytes, *, little_endian: bool, types_section: bool = False
) -> Iterator[UnitHeader]:
    """Every unit header in *data*, in order.

    *types_section* reads the DWARF 4 ``.debug_types`` header, which carries a
    signature and a type offset that a version-4 ``.debug_info`` header lacks.
    """
    order = "little" if little_endian else "big"

    def number(at: int, width: int) -> int:
        if at + width > len(data):
            raise ValueError(f"unit header at {offset} runs past the section")
        return int.from_bytes(data[at : at + width], order)  # type: ignore[arg-type]

    offset = 0
    while offset < len(data):
        length = number(offset, 4)
        pos, width = offset + 4, 4
        if length == 0xFFFFFFFF:
            length, pos, width = number(pos, 8), offset + 12, 8
        end = pos + length
        version = number(pos, 2)
        if not 2 <= version <= 5:
            raise ValueError(f"unit at {offset} has DWARF version {version}")
        pos += 2
        unit_type = UT_COMPILE
        signature = type_offset = None
        if version >= 5:
            unit_type, address_size = number(pos, 1), number(pos + 1, 1)
            abbrev = number(pos + 2, width)
            pos += 2 + width
            if unit_type in (UT_SKELETON, UT_SPLIT_COMPILE, *TYPE_UNITS):
                signature = number(pos, 8)
                pos += 8
            if unit_type in TYPE_UNITS:
                type_offset = number(pos, width)
                pos += width
        else:
            abbrev, address_size = number(pos, width), number(pos + width, 1)
            pos += width + 1
            if types_section:
                unit_type, signature = UT_TYPE, number(pos, 8)
                type_offset = number(pos + 8, width)
                pos += 8 + width
        if end > len(data) or end < pos:
            raise ValueError(f"unit at {offset} claims {length} bytes")
        yield UnitHeader(
            offset,
            length,
            end,
            version,
            unit_type,
            width,
            address_size,
            abbrev,
            pos,
            signature,
            type_offset,
        )
        offset = end


@dataclass(frozen=True)
class Contribution:
    """Where one packaged unit's sections start inside the package's own."""

    signature: int
    offsets: dict[int, int] = field(default_factory=dict)


def read_package_index(data: bytes, *, little_endian: bool) -> list[Contribution]:
    """The rows of a ``.debug_cu_index`` or ``.debug_tu_index``."""
    if not data:
        return []
    order = "little" if little_endian else "big"

    def number(at: int, width: int = 4) -> int:
        if at + width > len(data):
            raise ValueError("package index is truncated")
        return int.from_bytes(data[at : at + width], order)  # type: ignore[arg-type]

    # DWARF 5 narrowed the version to a half-word followed by padding; the GNU
    # version 2 index stores it as a word.
    version = number(0, 2) if number(0, 2) == 5 else number(0)
    if version not in (2, 5):
        raise ValueError(f"package index version {version} is not supported")
    columns, units, slots = number(4), number(8), number(12)
    hashes, rows = 16, 16 + 8 * slots
    ids = rows + 4 * slots
    table = ids + 4 * columns
    sections = [number(ids + 4 * c) for c in range(columns)]
    found = []
    for slot in range(slots):
        row = number(rows + 4 * slot)
        if row == 0:
            continue
        if row > units:
            raise ValueError(f"package index row {row} of {units}")
        base = table + 4 * columns * (row - 1)
        found.append(
            Contribution(
                number(hashes + 8 * slot, 8),
                {s: number(base + 4 * c) for c, s in enumerate(sections)},
            )
        )
    return found
