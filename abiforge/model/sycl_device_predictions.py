# SPDX-License-Identifier: Apache-2.0
"""What the Lean model proves about each SYCL device-interface cell.

``formal/lean/AbiLean/SyclDeviceInterface.lean`` gives every ordered pair of
states a set of reasons: what an old client meets, who meets it, and which breaks
an image's own records cannot show. This module reads its export.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from abiforge.model.sycl_device_space import Cell

EXPORT = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/sycl_device_interface.csv"
)


@dataclass(frozen=True)
class Predictions:
    #: ``family -> state names``, in the model's order.
    states: dict[str, tuple[str, ...]]
    #: ``family -> (reason, reach)``, from the lowest bit.
    reasons: dict[str, tuple[tuple[str, str], ...]]
    rows: dict[tuple[str, str], str]
    #: ``(family, state)`` to what the device image records of it.
    records: dict[tuple[str, str], str]

    def answers(self, cell: Cell) -> dict[str, str]:
        """``reason -> who meets it`` for the change from the old state."""
        digit = self.rows[cell.family, cell.old][
            self.states[cell.family].index(cell.new)
        ]
        return {
            reason: reach
            for bit, (reason, reach) in enumerate(self.reasons[cell.family])
            if int(digit, 16) >> bit & 1
        }


@cache
def predictions() -> Predictions:
    states: dict[str, list[str]] = {}
    reasons: dict[str, list[tuple[str, str]]] = {}
    rows, records = {}, {}
    with EXPORT.open(newline="", encoding="utf-8") as handle:
        for kind, family, *row in csv.reader(handle):
            if kind == "reason":
                reasons.setdefault(family, []).append((row[1], row[2]))
            elif kind == "record":
                records[family, row[0]] = row[1]
            else:
                states.setdefault(family, []).append(row[0])
                rows[family, row[0]] = row[1]
    return Predictions(
        {family: tuple(names) for family, names in states.items()},
        {family: tuple(items) for family, items in reasons.items()},
        rows,
        records,
    )
