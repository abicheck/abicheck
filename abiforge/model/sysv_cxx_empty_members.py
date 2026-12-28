# SPDX-License-Identifier: Apache-2.0
"""A fixed adjacent swap of potentially overlapping empty members."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = (
    "overlapping-empty-member-identity",
    "overlapping-empty-member-designator-order",
)
GEOMETRY = (4, 4, 0)


@dataclass(frozen=True, slots=True)
class Profile:
    repeated: bool
    swapped: bool

    @property
    def family(self) -> str:
        return "repeated" if self.repeated else "distinct"

    @property
    def name(self) -> str:
        return f"{self.family}-{'swapped' if self.swapped else 'ordered'}"

    @property
    def offsets(self) -> tuple[int, int]:
        if not self.repeated:
            return 0, 0
        return (1, 0) if self.swapped else (0, 1)

    @property
    def broken(self) -> bool:
        return self.repeated and self.swapped


PROFILES = tuple(Profile(*axes) for axes in product((True, False), (False, True)))
