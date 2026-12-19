# SPDX-License-Identifier: Apache-2.0
"""Validate the Lean schedule before acquiring a compiler or a checker."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from itertools import product
from pathlib import Path

EXPORT = Path(__file__).resolve().parents[2] / "formal/fixtures/family_reduction.csv"
FAMILIES = ("nested", "template", "template_static")
COUNTS = (2, 5)
WIDTHS = range(1, 12)


@dataclass(frozen=True)
class Variant:
    family: str
    count: int
    width: int
    representative: int
    stride: int
    offset: int
    size: int

    @property
    def selected(self) -> bool:
        return self.width == self.representative


def schedule(export: Path = EXPORT) -> list[Variant]:
    """Check the finite domain, layout and first member of every exported class.

    This projection retains the original array extent, the operation, and
    exact layout in bytes. All members of a class must still be challenged
    against the actual checker before transferring a result to that checker.
    """
    with export.open(newline="", encoding="utf-8") as stream:
        reader = csv.reader(stream)
        if next(reader, None) != [
            "family",
            "count",
            "width",
            "representative",
            "stride",
            "offset",
            "size",
        ]:
            raise ValueError("invalid family reduction header")
        rows = [
            Variant(
                family,
                int(count),
                int(width),
                int(rep),
                int(stride),
                int(offset),
                int(size),
            )
            for family, count, width, rep, stride, offset, size in reader
        ]
    if [(v.family, v.count, v.width) for v in rows] != list(
        product(FAMILIES, COUNTS, WIDTHS)
    ):
        raise ValueError("expected ordered, complete family reduction domain")

    first: dict[tuple[str, int, int], int] = {}
    for v in rows:
        # SysV AMD64 int occupies four bytes and is four-byte aligned.
        if v.family == "nested":
            stride = ((1 + v.width + 3) // 4) * 4 + 4
        elif v.family == "template":
            stride = ((4 + v.width + 3) // 4) * 4
        else:
            stride = 4
        # For C the final int of the last leaf starts four bytes before
        # the end of the packet. For C++ the int follows the array.
        offset = v.count * stride
        if (v.stride, v.offset, v.size) != (stride, offset, offset + 4):
            raise ValueError(f"layout disagrees with the exported projection: {v}")
        if first.setdefault((v.family, v.count, stride), v.width) != v.representative:
            raise ValueError(f"not the first width in this class: {v}")
    return rows
