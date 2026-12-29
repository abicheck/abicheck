# SPDX-License-Identifier: Apache-2.0
"""Weak ELF version-node checks and independent weak symbol lookup."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

from abiforge.model.sysv_cxx_guard_needed_version import SHAPES, Shape

WITNESSES = (
    "static-guard-weak-version-need-gate",
    "static-guard-weak-import-with-version-need",
)


@dataclass(frozen=True, slots=True)
class Profile:
    shape: Shape
    weak_need: bool
    weak_import: bool
    rescue: bool

    @property
    def consumer(self) -> str:
        needs = "weak-need" if self.weak_need else "hard-need"
        reference = "weak-import" if self.weak_import else "strong-import"
        return f"{needs}-{reference}"

    @property
    def name(self) -> str:
        return f"{self.shape}/{self.consumer}/{'rescue' if self.rescue else 'none'}"

    @property
    def representative(self) -> Profile:
        if self.shape == "removed" and not self.weak_need:
            return Profile(self.shape, self.weak_need, self.weak_import, False)
        return self

    @property
    def trace(self) -> tuple[int, int, int, int]:
        # Loaded, failure kind, cached result, seed relocation owner.
        if self.shape == "removed" and not self.weak_need:
            return 0, 1, -1, -1
        if self.rescue:
            return 1, 0, 41, 2
        if self.shape == "retained":
            return 1, 0, 17, 1
        if self.weak_import:
            return 1, 0, 91, -1
        return 0, 2, -1, -1


PROFILES = tuple(
    Profile(*axes)
    for axes in product(SHAPES, (False, True), (False, True), (False, True))
)
REPRESENTATIVES = tuple(dict.fromkeys(p.representative for p in PROFILES))
