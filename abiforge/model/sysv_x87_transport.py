# SPDX-License-Identifier: Apache-2.0
"""Named x87 arguments and returns in the default SysV AMD64 LP64 ABI."""

from __future__ import annotations

import csv
from dataclasses import dataclass, replace
from enum import StrEnum
from itertools import product
from pathlib import Path

from abiforge.model.sysv_call_allocation import GP_LIMIT, Arg, State, allocate

EXPORT = Path(__file__).resolve().parents[2] / "formal/fixtures/sysv_x87_transport.csv"
WITNESS = "sysv-x87-transport-composition"


class Shape(StrEnum):
    SCALAR = "scalar"
    SINGLETON = "singleton"
    COMPLEX = "complex"
    TAGGED = "tagged"


class Return(StrEnum):
    REAL = "st0"
    COMPLEX = "st0+st1"
    BUFFER = "rdi->rax"


_RESULTS = {
    Shape.SCALAR: Return.REAL,
    Shape.SINGLETON: Return.REAL,
    Shape.COMPLEX: Return.COMPLEX,
    Shape.TAGGED: Return.BUFFER,
}


def place(state: State, shape: Shape) -> tuple[tuple[str, ...], State]:
    start = state.stack + state.stack % 2
    end = start + (4 if shape in {Shape.COMPLEX, Shape.TAGGED} else 2)
    return tuple(f"m{i}" for i in range(start, end)), replace(state, stack=end)


@dataclass(frozen=True)
class Fixture:
    shape: Shape
    parity: int

    @property
    def result(self) -> Return:
        return _RESULTS[self.shape]

    def placements(self) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
        entry = State(gp=int(self.result == Return.BUFFER))
        count = GP_LIMIT - entry.gp + self.parity
        prefix, state = allocate((Arg.INT,) * count, initial=entry)
        wide, after = place(state, self.shape)
        tail, _ = allocate((Arg.INT, Arg.FP), initial=after)
        return tuple(pos for (pos,) in prefix), wide, tuple(pos for (pos,) in tail)


def certified_fixtures(path: Path = EXPORT) -> tuple[Fixture, ...]:
    fixtures = tuple(Fixture(shape, parity) for shape, parity in product(Shape, (0, 1)))
    expected = [
        [
            f.shape,
            str(f.parity),
            f.result,
            *("+".join(slots) for slots in f.placements()),
        ]
        for f in fixtures
    ]
    with path.open(newline="", encoding="utf-8") as stream:
        if list(csv.reader(stream)) != expected:
            raise ValueError(f"{path}: x87 transport differs from Lean")
    return fixtures
