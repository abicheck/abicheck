# SPDX-License-Identifier: Apache-2.0
"""Validate the finite Packet build schedule before compiling an upgrade.

A profile changes the replacement provider relative to one fixed default
baseline. Keep compiler, consumer and scanner evidence fixed within a replay.
"""

from __future__ import annotations

import csv
from collections.abc import Mapping
from dataclasses import dataclass
from itertools import product
from pathlib import Path

EXPORT = Path(__file__).resolve().parents[2] / "formal/fixtures/upgrade_flags.csv"
_COLUMNS = "id,representative,size,align,mode_size,wchar_size,mode_at,code_at,tail_at"
Layout = tuple[int, int, int, int, int, int, int]


@dataclass(frozen=True)
class Profile:
    opt: str
    pack: int | None
    short_enums: bool
    short_wchar: bool
    layout: Layout
    representative: str

    @property
    def id(self) -> str:
        return _id(self.opt, self.pack, self.short_enums, self.short_wchar)

    @property
    def selected(self) -> bool:
        return self.id == self.representative


def _id(opt: str, pack: int | None, enums: bool, wchar: bool) -> str:
    return f"{opt}-p{pack or 0}-e{int(enums)}-w{int(wchar)}"


def _layout(pack: int | None, enums: bool, wchar: bool) -> Layout:
    """Lay out each field in declaration order on little-endian SysV AMD64."""
    mode, code = (1 if enums else 4), (2 if wchar else 4)
    cursor, alignment = 0, 1
    offsets = []
    for size, natural in ((1, 1), (mode, mode), (code, code), (12, 1)):
        boundary = min(natural, pack or natural)
        alignment = max(alignment, boundary)
        cursor += (-cursor) % boundary
        offsets.append(cursor)
        cursor += size
    cursor += (-cursor) % alignment
    return cursor, alignment, mode, code, offsets[1], offsets[2], offsets[3]


def profiles(export: Path = EXPORT) -> tuple[Profile, ...]:
    """Check every Lean row, including its canonical build and exact domain."""
    with export.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.reader(stream))
    if not rows or rows[0] != _COLUMNS.split(","):
        raise ValueError("invalid Packet schedule header")
    grid = product(("O2", "O0"), (None, 1, 2, 4), (False, True), (False, True))
    first: dict[Layout, str] = {}
    result = []
    for (opt, pack, enums, wchar), row in zip(grid, rows[1:], strict=True):
        layout = _layout(pack, enums, wchar)
        name = _id(opt, pack, enums, wchar)
        rep = first.setdefault(layout, name)
        if row != [name, rep, *map(str, layout)]:
            raise ValueError(f"invalid Packet schedule row for {name}: {row}")
        result.append(Profile(opt, pack, enums, wchar, layout, rep))
    return tuple(result)


def check_transfer(observations: Mapping[str, object]) -> None:
    """Require a complete replay and equality within every layout class.

    A baseline checker and each mutant must pass separately before claiming
    transfer of fault detection. A reduced-only run cannot test this premise.
    """
    grid = profiles()
    expected = {p.id for p in grid}
    if expected != observations.keys():
        raise ValueError(
            f"Packet replay domain changed: {sorted(expected ^ observations.keys())}"
        )
    for p in grid:
        if observations[p.id] != observations[p.representative]:
            raise ValueError(
                f"Packet {p.id} differs from representative {p.representative}"
            )
