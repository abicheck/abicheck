# SPDX-License-Identifier: Apache-2.0
"""SysV AMD64 transport for two naturally aligned eightbytes plus a tail."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product


@dataclass(frozen=True)
class Boundary:
    prefix: int
    sret: bool
    # None denotes a pointer/count span. Otherwise the first slot is a
    # double preceded by this many double arguments.
    doubles: int | None


CASES = tuple(
    Boundary(*values) for values in product((4, 5, 6), (False, True), (None, 0, 8))
)


def locations(case: Boundary, aggregate: bool) -> tuple[int, int, int]:
    """Marker IDs for payload, count and tail. GP=1..6, SSE=11..18, stack=21+."""
    if case not in CASES:
        raise ValueError("unsupported boundary")
    gp = case.prefix + int(case.sret)
    fp = case.doubles or 0
    stack = max(0, gp - 6)
    mixed = case.doubles is not None

    def integer() -> int:
        nonlocal gp, stack
        if gp < 6:
            gp += 1
            return gp
        stack += 1
        return 20 + stack

    def floating() -> int:
        nonlocal stack
        if fp < 8:
            return 11 + fp
        stack += 1
        return 20 + stack

    fits = gp + (1 if mixed else 2) <= 6 and (not mixed or fp < 8)
    if aggregate and not fits:
        first, second = 21 + stack, 22 + stack
        stack += 2
    else:
        first = floating() if mixed else integer()
        second = integer()
    return first, second, integer()
