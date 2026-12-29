# SPDX-License-Identifier: Apache-2.0
"""Adjacent base swaps with one data-bearing base on Itanium LP64."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = ("mixed-empty-base-address-conflict",)
SHAPE = (16, 16)


@dataclass(frozen=True, slots=True)
class Profile:
    shared: bool
    swapped: bool

    @property
    def family(self) -> str:
        return "shared" if self.shared else "distinct"

    @property
    def name(self) -> str:
        return f"{self.family}-{'swapped' if self.swapped else 'ordered'}"

    @property
    def offsets(self) -> tuple[int, int, int]:
        if not self.shared:
            return 0, 0, 4
        return (4, 0, 8) if self.swapped else (0, 4, 4)


PROFILES = tuple(Profile(*axes) for axes in product((True, False), (False, True)))
