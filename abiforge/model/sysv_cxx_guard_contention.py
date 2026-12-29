# SPDX-License-Identifier: Apache-2.0
"""Model a second caller arriving during a local-static initialization."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = ("hidden-static-guard-concurrent-publication",)


@dataclass(frozen=True, slots=True)
class Profile:
    bypass: bool
    overlap: bool

    @property
    def name(self) -> str:
        return f"{self.policy}-{self.schedule}"

    @property
    def policy(self) -> str:
        return "bypass" if self.bypass else "wait"

    @property
    def schedule(self) -> str:
        return "overlap" if self.overlap else "serial"

    @property
    def representative(self) -> Profile:
        return self if self.overlap else Profile(False, False)

    @property
    def trace(self) -> tuple[int, ...]:
        early = self.bypass and self.overlap
        acquired = 0 if self.overlap and not self.bypass else -1
        return 73, -1 if early else 73, 73, 1, acquired, int(early)


PROFILES = tuple(Profile(*flags) for flags in product((False, True), repeat=2))
REPRESENTATIVES = tuple(dict.fromkeys(p.representative for p in PROFILES))
