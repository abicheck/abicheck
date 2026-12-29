# SPDX-License-Identifier: Apache-2.0
"""An eager version-node check and an independently timed PLT lookup."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from typing import Literal

WITNESSES = (
    "static-guard-needed-version-node-gate",
    "static-guard-needed-version-symbol-resolution",
)
Shape = Literal["retained", "hole", "removed"]
Rescue = Literal["none", "before", "after"]
SHAPES: tuple[Shape, ...] = ("retained", "hole", "removed")
RESCUES: tuple[Rescue, ...] = ("none", "before", "after")


@dataclass(frozen=True, slots=True)
class Profile:
    shape: Shape
    lazy: bool
    rescue: Rescue

    @property
    def name(self) -> str:
        return "-".join((self.shape, *self.arguments))

    @property
    def arguments(self) -> tuple[str, str]:
        return "lazy" if self.lazy else "now", self.rescue

    @property
    def representative(self) -> Profile:
        if self.shape == "removed":
            return Profile("removed", False, "none")
        if self.rescue == "after":
            return Profile(self.shape, self.lazy, "before" if self.lazy else "none")
        return self

    @property
    def trace(self) -> tuple[int, ...]:
        # Loaded, failure kind, cached value, resolved owner, pre-call PLT owner.
        if self.shape == "removed":
            return 0, 1, -1, -1, -1
        if self.shape == "hole" and self.rescue != "before" and not self.lazy:
            return 0, 2, -1, -1, -1
        if self.shape == "hole" and self.rescue == "none":
            return 1, 3, -1, -1, 0
        rescue = self.rescue == "before" or (self.rescue == "after" and self.lazy)
        owner = 2 if rescue else 1
        return 1, 0, 41 if rescue else 17, owner, 0 if self.lazy else owner


PROFILES = tuple(Profile(*axes) for axes in product(SHAPES, (False, True), RESCUES))
REPRESENTATIVES = tuple(dict.fromkeys(p.representative for p in PROFILES))
