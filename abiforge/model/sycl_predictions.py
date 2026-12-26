# SPDX-License-Identifier: Apache-2.0
"""What the Lean model proves about each SYCL host-interface cell.

``formal/lean/AbiLean/SyclHostSlots.lean`` states which spellings name one
type, each type's layout, and what a changed type does in each position. This
module reads its export. ``run/sycl_host_slots.py`` holds the export against
the compilers and the checker.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from abiforge.model.sycl_space import Cell

EXPORT = Path(__file__).resolve().parents[2] / "formal/fixtures/sycl_host_slots.csv"


@dataclass(frozen=True)
class State:
    #: The first state of the family that is the same type.
    canonical: int
    size: int
    align: int
    #: The size without the tail padding that a derived class reuses.
    data_size: int
    #: Returned in registers, not through a hidden pointer.
    registers: bool
    copyable: bool
    is_class: bool
    #: An ABI tag, which an exported name that does not show the type takes.
    tag: bool


@dataclass(frozen=True)
class Predictions:
    states: dict[tuple[str, int], State]
    cells: dict[str, int]
    #: ``(position, same type, same size, same tail, same return, converts,
    #: same tag)`` to the least severe true verdict.
    impacts: dict[tuple[str, bool, bool, bool, bool, bool, bool], str]
    transports: dict[str, str]
    #: ``(family, new state, old state)`` of each pointer conversion.
    conversions: frozenset[tuple[str, int, int]]

    def same_type(self, cell: Cell) -> bool:
        old, new = self.pair(cell)
        return old.canonical == new.canonical and not any(cell.transports)

    def pair(self, cell: Cell) -> tuple[State, State]:
        old, new = cell.states
        return self.states[cell.family, old], self.states[cell.family, new]

    def impact(self, cell: Cell) -> str:
        if any(cell.transports):
            old, new = (self.transports[name] for name in cell.transports)
            return "NO_CHANGE" if old == new else "BREAKING"
        before, after = self.pair(cell)
        return self.impacts[
            cell.position,
            self.same_type(cell),
            (before.size, before.align) == (after.size, after.align),
            before.data_size == after.data_size,
            before.registers == after.registers,
            self.converts(cell),
            before.tag == after.tag,
        ]

    def converts(self, cell: Cell) -> bool:
        """A new value initializes the pointer that an old client declared."""
        old, new = cell.states
        return not any(cell.transports) and (
            (cell.family, new, old) in self.conversions
        )


@cache
def predictions() -> Predictions:
    states, cells, impacts, transports = {}, {}, {}, {}
    conversions = set()
    with EXPORT.open(newline="", encoding="utf-8") as handle:
        for kind, *row in csv.reader(handle):
            if kind == "state":
                family = row[0]
                index, canonical, size, align, data_size = map(int, row[1:6])
                states[family, index] = State(
                    canonical,
                    size,
                    align,
                    data_size,
                    row[6] == "1",
                    row[7] == "1",
                    row[8] == "1",
                    row[9] == "1",
                )
                cells[family] = int(row[10])
            elif kind == "impact":
                a, b, c, d, e, f = (bit == "1" for bit in row[1:7])
                impacts[row[0], a, b, c, d, e, f] = row[7]
            elif kind == "converts":
                conversions.add((row[0], int(row[1]), int(row[2])))
            else:
                transports[row[0]] = row[1]
    return Predictions(states, cells, impacts, transports, frozenset(conversions))
