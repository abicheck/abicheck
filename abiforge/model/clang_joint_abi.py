# SPDX-License-Identifier: Apache-2.0
"""Three interacting layout switches and their C aggregate model."""

from __future__ import annotations

from itertools import product

from abiforge.model.clang_abi import HISTORIES

TARGETS = ("x86_64-linux-gnu", "aarch64-linux-gnu", "i386-linux-gnu")
SWITCHES = (
    ("-fpack-struct=0", "-fpack-struct=1"),
    ("-fno-short-enums", "-fshort-enums"),
    ("-fno-short-wchar", "-fshort-wchar"),
)
Cell = tuple[int, int, int]


def schedule(full: bool):
    return product(range(4 if full else 2), repeat=3)


def representative(cell: Cell) -> Cell:
    pack, enum, wchar = cell
    return (
        int(HISTORIES[pack][-1]),
        int(HISTORIES[enum][-1]),
        int(HISTORIES[wchar][-1]),
    )


def arguments(cell: Cell) -> list[str]:
    return [
        choices[state]
        for choices, history in zip(SWITCHES, cell, strict=True)
        for state in HISTORIES[history]
    ]


def layout(cell: Cell) -> list[int]:
    pack, short_enum, short_wchar = representative(cell)
    enum_width = 1 if short_enum else 4
    wchar_width = 2 if short_wchar else 4
    bounds = (1, 1, 1, 1) if pack else (1, enum_width, wchar_width, 1)
    widths = (1, enum_width, wchar_width, 1)
    size = 0
    offsets = []
    for width, bound in zip(widths, bounds, strict=True):
        offset = -(-size // bound) * bound
        offsets.append(offset)
        size = offset + width
    alignment = max(bounds)
    return [
        -(-size // alignment) * alignment,
        alignment,
        *offsets,
        enum_width,
        wchar_width,
    ]
