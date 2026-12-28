# SPDX-License-Identifier: Apache-2.0
"""SysV AMD64 va_list cursors for a bounded set of promoted payload types."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from enum import StrEnum
from itertools import product
from pathlib import Path

from abiforge.model.sysv_call_allocation import GP_LIMIT, SSE_LIMIT, Arg, State, step
from abiforge.model.sysv_x87_transport import Shape, place

EXPORT = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/sysv_variadic_cursor.csv"
)
WITNESS = "sysv-variadic-cursor-composition"


class Payload(StrEnum):
    INTEGER = "integer"
    DOUBLE = "double"
    MIXED = "mixed"
    EXTENDED = "extended"


_ORDINARY = {
    Payload.INTEGER: Arg.INT,
    Payload.DOUBLE: Arg.FP,
    Payload.MIXED: Arg.INT_FP,
}


@dataclass(frozen=True)
class Fixture:
    initial: State
    payload: Payload

    def trace(self) -> tuple[int, ...]:
        states = [self.initial]
        for payload in (self.payload, Payload.INTEGER, Payload.DOUBLE):
            if payload == Payload.EXTENDED:
                _, state = place(states[-1], Shape.SCALAR)
            else:
                _, state = step(states[-1], _ORDINARY[payload])
            states.append(state)
        return (
            states[-1].sse,
            *(
                value
                for state in states
                for value in (
                    8 * state.gp,
                    48 + 16 * state.sse,
                    8 * (state.stack - self.initial.stack),
                )
            ),
        )


def certified_fixtures(path: Path = EXPORT) -> tuple[Fixture, ...]:
    pressures = (
        [
            State(gp, sse)
            for gp, sse in product(range(1, GP_LIMIT + 1), range(SSE_LIMIT + 1))
        ]
        + [State(0, sse) for sse in range(1, SSE_LIMIT + 1)]
        + [State(GP_LIMIT, sse, 1) for sse in range(SSE_LIMIT + 1)]
        + [State(gp, SSE_LIMIT, 1) for gp in range(GP_LIMIT)]
    )
    fixtures = tuple(
        Fixture(state, payload) for state, payload in product(pressures, Payload)
    )
    expected = [
        [
            str(v)
            for v in (
                f.initial.gp,
                f.initial.sse,
                f.initial.stack,
                f.payload,
                *f.trace(),
            )
        ]
        for f in fixtures
    ]
    with path.open(newline="", encoding="utf-8") as stream:
        if list(csv.reader(stream)) != expected:
            raise ValueError(f"{path}: variadic cursor trace differs from Lean")
    return fixtures
