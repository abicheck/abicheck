# SPDX-License-Identifier: Apache-2.0
"""Check the Lean table and select ordered release pairs before compiling."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from itertools import permutations, product
from pathlib import Path

EXPORT = Path(__file__).resolve().parents[2] / "formal/fixtures/nested_upgrades.csv"
_COLUMNS = "id,as_old,as_new,width,alignment,stride,second_mode,marker,size"


@dataclass(frozen=True)
class Profile:
    name: str
    flags: tuple[str, ...]
    layout: tuple[int, ...]
    as_old: str
    as_new: str


def _record(fields: list[tuple[int, int]]) -> tuple[int, int, list[int]]:
    # Each field carries its storage size and its effective alignment.
    offsets = []
    cursor = 0
    boundary = 1
    for size, alignment in fields:
        while cursor % alignment:
            cursor += 1
        offsets.append(cursor)
        cursor += size
        boundary = max(boundary, alignment)
    while cursor % boundary:
        cursor += 1
    return cursor, boundary, offsets


def _measure(cap: int, short: bool) -> tuple[int, ...]:
    byte = (1, 1)
    width = 1 if short else 4
    stride, align, leaf = _record([byte, (width, min(width, cap or width)), byte])
    size, boundary, batch = _record([byte, (2 * stride, align), byte])
    return width, boundary, stride, batch[1] + stride + leaf[1], batch[2], size


def profiles(path: Path = EXPORT) -> list[Profile]:
    with path.open(newline="", encoding="utf-8") as src:
        rows = list(csv.reader(src))
    if not rows or rows[0] != _COLUMNS.split(","):
        raise ValueError("invalid nested layout columns")
    grid = product((2, 0), (0, 1, 2, 4), (False, True))
    first: dict[tuple[int, ...], str] = {}
    result = []
    for (opt, cap, short), row in zip(grid, rows[1:], strict=True):
        suffix = f"p{cap}-e{int(short)}"
        name = f"O{opt}-{suffix}"
        layout = _measure(cap, short)
        canonical = first.setdefault(layout, suffix)
        old, new = f"O2-{canonical}", f"O0-{canonical}"
        if row != [name, old, new, *map(str, layout)]:
            raise ValueError(f"unexpected nested upgrade profile for {name}: {row}")
        flags = [f"-O{opt}"]
        if cap:
            flags.append(f"-fpack-struct={cap}")
        if short:
            flags.append("-fshort-enums")
        result.append(Profile(name, tuple(flags), layout, old, new))
    return result


def schedule(reduced: bool) -> list[tuple[Profile, Profile]]:
    return [
        (a, b)
        for a, b in permutations(profiles(), 2)
        if not reduced or (a.name, b.name) == (a.as_old, b.as_new)
    ]
