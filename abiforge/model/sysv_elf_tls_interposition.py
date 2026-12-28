# SPDX-License-Identifier: Apache-2.0
"""Local versus interposable TLS in two fixed ELF dependency orders."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = ("elf-tls-symbolic-interposition",)
MODES = ("default", "functions", "symbolic")
SIDES = ("left", "right")


@dataclass(frozen=True, slots=True)
class Profile:
    left: str
    right: str

    @property
    def name(self) -> str:
        return f"{self.left}-{self.right}"

    @property
    def representative(self) -> Profile:
        return Profile(
            "symbolic" if self.left == "symbolic" else "default",
            "symbolic" if self.right == "symbolic" else "default",
        )

    def expected(self, first: str) -> tuple[int, ...]:
        trailing = self.right if first == "left" else self.left
        if trailing == "symbolic":
            return 0, 17, 29, 41, 59
        initial = 17 if first == "left" else 29
        return 1, initial, initial, 59, 59


PROFILES = tuple(Profile(*args) for args in product(MODES, repeat=2))
BASELINE = Profile("default", "default")
REPRESENTATIVES = tuple(dict.fromkeys(p.representative for p in PROFILES))
