# SPDX-License-Identifier: Apache-2.0
"""Independent check of the SysV AMD64 mixed aggregate schedule."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from itertools import product
from pathlib import Path

EXPORT = Path(__file__).resolve().parents[2] / "formal/fixtures/mixed_transport.csv"
_COLUMNS = "gp,fp,rep_gp,rep_fp,old_pair,old_gp,old_fp,new_pair,new_gp,new_fp"


@dataclass(frozen=True)
class Pressure:
    gp: int
    fp: int
    rep_gp: int
    rep_fp: int
    routes: tuple[int, ...]

    @property
    def selected(self) -> bool:
        return (self.gp, self.fp) == (self.rep_gp, self.rep_fp)


def schedule(export: Path = EXPORT) -> list[Pressure]:
    """Validate the complete grid and minimal representatives before any build."""
    with export.open(newline="", encoding="utf-8") as stream:
        reader = csv.reader(stream)
        if next(reader, None) != _COLUMNS.split(","):
            raise ValueError("invalid transport header")
        rows = [
            Pressure(g, f, rg, rf, tuple(bits))
            for g, f, rg, rf, *bits in (map(int, row) for row in reader)
        ]
    if [(r.gp, r.fp) for r in rows] != list(product(range(7), range(9))):
        raise ValueError("incomplete or unordered pressure grid")
    first: dict[tuple[int, ...], tuple[int, int]] = {}
    for r in rows:
        # Count free registers independently. The packed double is unaligned.
        g, f = 6 - r.gp, 8 - r.fp
        take = int(min(g, f) > 0)
        if r.routes != (take, g > take, f > take, 0, g > 0, f > 0):
            raise ValueError(f"incorrect transport key: {r}")
        if first.setdefault(r.routes, (r.gp, r.fp)) != (r.rep_gp, r.rep_fp):
            raise ValueError(f"incorrect representative: {r}")
    return rows
