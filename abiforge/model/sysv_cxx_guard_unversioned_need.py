# SPDX-License-Identifier: Apache-2.0
"""Unversioned named providers under a retained strong version need."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from typing import Literal

from abiforge.model.sysv_cxx_guard_needed_version import (
    RESCUES,
    Profile as VersionedProfile,
    Rescue,
    Shape as NeededShape,
)

WITNESSES = ("static-guard-unversioned-needed-fallback",)
Shape = Literal["retained", "plain", "plain-missing", "empty-required", "empty-other"]
SHAPES: tuple[Shape, ...] = (
    "retained",
    "plain",
    "plain-missing",
    "empty-required",
    "empty-other",
)


@dataclass(frozen=True, slots=True)
class Profile:
    shape: Shape
    lazy: bool
    rescue: Rescue

    @property
    def projected(self) -> VersionedProfile:
        shape: NeededShape = (
            "hole"
            if self.shape == "plain-missing"
            else "removed"
            if self.shape == "empty-other"
            else "retained"
        )
        return VersionedProfile(shape, self.lazy, self.rescue)

    @property
    def arguments(self) -> tuple[str, str]:
        return self.projected.arguments

    @property
    def name(self) -> str:
        return "-".join((self.shape, *self.arguments))

    @property
    def representative(self) -> Profile:
        p = self.projected.representative
        return Profile(self.shape, p.lazy, p.rescue)

    @property
    def trace(self) -> tuple[int, ...]:
        return self.projected.trace

    @property
    def startup_trace(self) -> tuple[int, ...]:
        # main reached, failure kind, cached value, version information warning.
        if self.shape == "empty-other":
            return 0, 1, -1, 0
        if self.shape == "plain-missing":
            return 1, 3, -1, 1
        return 1, 0, 17, int(self.shape == "plain")


PROFILES = tuple(Profile(*axes) for axes in product(SHAPES, (False, True), RESCUES))
REPRESENTATIVES = tuple(dict.fromkeys(p.representative for p in PROFILES))
