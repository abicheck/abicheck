# SPDX-License-Identifier: Apache-2.0
"""G1. A pre-build schedule for the six explicit GCC configuration_grid.py axes.

This is a single C++ translation unit on x86_64-linux-gnu, GCC 14.2.0.
Provider and consumer share flags. Other contexts require a fresh model.
"""

from __future__ import annotations

from itertools import product
from typing import NamedTuple

AXES = (
    ("dialect", "-std=c++11", "-std=c++23"),
    ("opt", "-O0", "-O2"),
    ("enum", "-fno-short-enums", "-fshort-enums"),
    ("pack", "-fpack-struct=16", "-fpack-struct=1"),
    ("rtti", "-frtti", "-fno-rtti"),
    ("character", "-fsigned-char", "-funsigned-char"),
)


class Cell(NamedTuple):
    dialect: int
    optimized: int
    short_enum: int
    packed: int
    no_rtti: int
    unsigned_char: int


class Schedules(NamedTuple):
    separate: tuple[Cell, ...]
    joint: tuple[Cell, ...]


def effective(options: tuple[str, ...]) -> Cell | None:
    """Last setting wins within each of these six pairs only.

    Keep the original argv for any frontend comparison. No assumed defaults
    and no silent dropping of unmodeled options.
    """
    known = {
        flag: (axis, bit) for axis, *flags in AXES for bit, flag in enumerate(flags)
    }
    values = {}
    for flag in options:
        if flag not in known:
            return None
        name, bit = known[flag]
        values[name] = bit
    if len(values) != len(AXES):
        return None
    return Cell(*(values[axis] for axis, _, _ in AXES))


def plan() -> Schedules:
    """Construct witnesses without enumerating the full grid or reading a receipt."""
    # One build has one layout. Spend the eight required layout cells on
    # all four (opt, no_rtti) pairs and both dialects in parallel.
    separate = tuple(
        Cell(char, enum, enum, pack, pack, char)
        for enum, pack, char in product((0, 1), repeat=3)
    )
    # One build has one triple. Each layout can combine with both dialects
    # and both outcomes of __OPTIMIZE__ && !__GXX_RTTI. Pick 00 or 11.
    joint = tuple(
        Cell(dialect, long_arg, enum, pack, long_arg, char)
        for dialect, long_arg, enum, pack, char in product((0, 1), repeat=5)
    )
    return Schedules(separate, joint)


def predict(cell: Cell) -> tuple[str, str, str]:
    """Predict the three output columns from the fixture and ABI assumptions."""
    # Row { char c; E e; double d; }. Natural E alignment equals its width.
    # The unpacked enum ends at byte 2 or 8, so d always starts at byte 8.
    width = 1 if cell.short_enum else 4
    offset = 1 if cell.packed else width
    size, alignment = (offset + width + 8, 1) if cell.packed else (16, 8)
    layout = f"{size},{alignment},{offset},{width},{1 - cell.unsigned_char}"
    joint = "joint(long)" if cell.optimized and cell.no_rtti else "joint(int)"
    dialect = "dialect(char32_t)" if cell.dialect else "dialect(int)"
    return layout, joint, dialect
