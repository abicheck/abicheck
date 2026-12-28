# SPDX-License-Identifier: Apache-2.0
"""Stack and SSE-bank placement for full-width named SysV AMD64 vectors."""

from __future__ import annotations

import csv
from dataclasses import dataclass, replace
from itertools import product
from pathlib import Path

from abiforge.model.sysv_call_allocation import GP_LIMIT, SSE_LIMIT, Arg, State, step

EXPORT = Path(__file__).resolve().parents[2] / "formal/fixtures/sysv_vector_stack.csv"
WITNESS = "sysv-full-width-vector-stack-composition"
WIDTHS = (16, 32, 64)


@dataclass(frozen=True)
class Fixture:
    sse: int
    stack: int
    first: int
    second: int

    def trace(self) -> tuple[tuple[tuple[str, ...], ...], int, State]:
        state = State(GP_LIMIT, self.sse, self.stack)
        alignment = 16
        placements: list[tuple[str, ...]] = []
        for width in (self.first, self.second):
            if state.sse < SSE_LIMIT:
                placements.append((f"x{state.sse}",))
                state = replace(state, sse=state.sse + 1)
            else:
                count = width // 8
                start = (state.stack + count - 1) // count * count
                end = start + count
                placements.append(tuple(f"m{i}" for i in range(start, end)))
                alignment = max(alignment, width)
                state = replace(state, stack=end)
        for arg in (Arg.INT, Arg.FP):
            slots, state = step(state, arg)
            placements.append(slots)
        return tuple(placements), alignment, state


def certified_fixtures(path: Path = EXPORT) -> tuple[Fixture, ...]:
    fixtures = tuple(
        Fixture(*row) for row in product((6, 7, 8), range(8), WIDTHS, WIDTHS)
    )
    expected = []
    for f in fixtures:
        locations, alignment, _ = f.trace()
        expected.append(
            [
                str(f.sse),
                str(f.stack),
                str(f.first),
                str(f.second),
                str(alignment),
                *("+".join(slots) for slots in locations),
            ]
        )
    with path.open(newline="", encoding="utf-8") as stream:
        if list(csv.reader(stream)) != expected:
            raise ValueError(f"{path}: vector stack layout differs from Lean")
    return fixtures
