# SPDX-License-Identifier: Apache-2.0
"""Itanium invisible arguments and results composed with the SysV allocator."""

from __future__ import annotations

import csv
from dataclasses import dataclass, replace
from itertools import product
from pathlib import Path

from abiforge.model.sysv_call_allocation import (
    GP_LIMIT,
    SSE_LIMIT,
    Arg,
    State,
    allocate,
)

EXPORT = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/sysv_cxx_invisible_call.csv"
)
BASIS_EXPORT = EXPORT.with_stem(f"{EXPORT.stem}_basis")
WITNESS = "cxx-sysv-invisible-call-composition"


@dataclass(frozen=True)
class Fixture:
    receiver: bool
    copy: bool
    destructor: bool
    gp: int
    sse: int

    def hidden(self) -> tuple[Arg, ...]:
        return (Arg.INT,) * (int(self.destructor) + int(self.receiver))

    def prefix(self) -> tuple[Arg, ...]:
        return (Arg.INT,) * self.gp + (Arg.FP,) * self.sse

    def suffix(self) -> tuple[Arg, ...]:
        return Arg.INT if self.copy else Arg.INT_FP, Arg.INT, Arg.FP

    def trace(self) -> tuple[tuple[tuple[str, ...], ...], State]:
        return allocate((*self.hidden(), *self.prefix(), *self.suffix()))

    def representative(self) -> Fixture:
        hidden = len(self.hidden())
        used_gp = hidden + self.gp
        gp_demand = 1 if not self.copy and self.sse == SSE_LIMIT else 2
        sse_demand = 1 if self.copy or used_gp >= GP_LIMIT else 2
        return replace(
            self,
            gp=0
            if used_gp + gp_demand <= GP_LIMIT
            else min(self.gp, GP_LIMIT - hidden),
            sse=0 if self.sse + sse_demand <= SSE_LIMIT else self.sse,
        )


def certified_fixtures(
    path: Path | None = None, *, compact: bool = False
) -> tuple[Fixture, ...]:
    fixtures = tuple(
        Fixture(receiver, copy, destructor, gp, sse)
        for (receiver, copy, destructor), gp, sse in product(
            product((False, True), repeat=3), range(GP_LIMIT + 1), range(SSE_LIMIT + 1)
        )
    )
    if compact:
        fixtures = tuple(f for f in fixtures if f == f.representative())
    if path is None:
        path = BASIS_EXPORT if compact else EXPORT
    expected = [
        [
            str(int(f.receiver)),
            str(int(f.copy)),
            str(int(f.destructor)),
            str(f.gp),
            str(f.sse),
            *("+".join(group) for group in f.trace()[0]),
        ]
        for f in fixtures
    ]
    with path.open(newline="", encoding="utf-8") as stream:
        if list(csv.reader(stream)) != expected:
            raise ValueError(f"{path}: invisible argument placement differs from Lean")
    return fixtures
