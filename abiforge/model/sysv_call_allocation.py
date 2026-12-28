# SPDX-License-Identifier: Apache-2.0
"""Named SysV AMD64 arguments after classification into ordinary eightbytes."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from enum import StrEnum
from itertools import product
from pathlib import Path

EXPORT = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/sysv_call_allocation.csv"
)
WITNESS = "sysv-named-call-allocation-composition"
GP_LIMIT = 6
SSE_LIMIT = 8


class Arg(StrEnum):
    INT = "i"
    FP = "s"
    INT_INT = "ii"
    INT_FP = "is"
    FP_INT = "si"
    FP_FP = "ss"
    MEMORY = "mmm"


@dataclass(frozen=True)
class State:
    gp: int = 0
    sse: int = 0
    stack: int = 0


@dataclass(frozen=True)
class Classified:
    payload: str | None
    stack_slots: int


def step(state: State, arg: Arg | Classified) -> tuple[tuple[str, ...], State]:
    if isinstance(arg, Classified):
        payload, count = arg.payload, arg.stack_slots
    else:
        payload, count = (None if arg == Arg.MEMORY else str(arg)), len(arg)
    gp = state.gp + (payload or "").count("i")
    sse = state.sse + (payload or "").count("s")
    if payload is None or gp > GP_LIMIT or sse > SSE_LIMIT:
        end = state.stack + count
        return tuple(f"m{i}" for i in range(state.stack, end)), State(
            state.gp, state.sse, end
        )

    slots = []
    next_gp, next_sse = state.gp, state.sse
    for word in payload:
        if word == "i":
            slots.append(f"g{next_gp}")
            next_gp += 1
        else:
            slots.append(f"x{next_sse}")
            next_sse += 1
    return tuple(slots), State(gp, sse, state.stack)


def allocate(
    args: tuple[Arg | Classified, ...], *, initial: State = State()
) -> tuple[tuple[tuple[str, ...], ...], State]:
    state = initial
    positions = []
    for arg in args:
        slots, state = step(state, arg)
        positions.append(slots)
    return tuple(positions), state


def certified_transitions(path: Path = EXPORT) -> tuple[tuple[State, Arg], ...]:
    """Match every finite register transition against Lean at stack origin."""
    grid = tuple(
        (State(gp, sse), arg)
        for gp, sse, arg in product(range(GP_LIMIT + 1), range(SSE_LIMIT + 1), Arg)
    )
    with path.open(newline="", encoding="utf-8") as stream:
        actual = list(csv.reader(stream))
    expected = []
    for state, arg in grid:
        slots, after = step(state, arg)
        expected.append(
            [
                str(state.gp),
                str(state.sse),
                str(arg),
                "+".join(slots),
                str(after.gp),
                str(after.sse),
                str(after.stack),
            ]
        )
    if actual != expected:
        raise ValueError(f"{path}: transition table differs from the allocator")
    return grid
