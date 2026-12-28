# SPDX-License-Identifier: Apache-2.0
"""Explicit rejection of a recursive slot versus an independent nested guard."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = ("hidden-static-guard-cross-slot-reentry",)


@dataclass(frozen=True, slots=True)
class Profile:
    global_barrier: bool
    peer: bool
    start_one: bool

    @property
    def name(self) -> str:
        return f"{self.policy}-{self.route}-{self.slot}"

    @property
    def policy(self) -> str:
        return "global" if self.global_barrier else "per-slot"

    @property
    def route(self) -> str:
        return "peer" if self.peer else "same"

    @property
    def slot(self) -> int:
        return int(self.start_one)

    @property
    def representative(self) -> Profile:
        return self if self.peer else Profile(False, False, self.start_one)

    @property
    def trace(self) -> tuple[int, ...]:
        nested = self.peer and not self.global_barrier
        owner = 100 + self.slot
        other = 71 - self.slot
        return (
            self.slot,
            int(self.peer),
            owner,
            other if nested else -1,
            owner,
            other,
            1,
            int(nested),
            1,
            int(nested),
        )


PROFILES = tuple(Profile(*axes) for axes in product((False, True), repeat=3))
REPRESENTATIVES = tuple(dict.fromkeys(p.representative for p in PROFILES))
