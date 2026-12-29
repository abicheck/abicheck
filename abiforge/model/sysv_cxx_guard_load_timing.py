# SPDX-License-Identifier: Apache-2.0
"""A preinitialized third provider entering an eager glibc load sequence."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from typing import Literal

WITNESSES = ("static-guard-late-third-provider-preemption",)
Timing = Literal["early", "between", "late"]
TIMINGS: tuple[Timing, ...] = ("early", "between", "late")


@dataclass(frozen=True, slots=True)
class Profile:
    exposed: bool
    third_global: bool
    timing: Timing
    right_call: bool

    @property
    def guard_export(self) -> bool:
        return self.exposed

    @property
    def storage_export(self) -> bool:
        return self.exposed

    @property
    def exports(self) -> str:
        return "exposed" if self.exposed else "hidden"

    @property
    def arguments(self) -> tuple[str, ...]:
        return (
            "global" if self.third_global else "local",
            "load-left",
            "right-first" if self.right_call else "left-first",
            "guards",
            "third",
            self.timing,
        )

    @property
    def name(self) -> str:
        return "-".join(
            (self.exports, self.arguments[0], self.timing, self.arguments[2])
        )

    @property
    def representative(self) -> Profile:
        if self.exposed and self.third_global and self.timing == "early":
            return Profile(True, True, "early", False)
        return self

    @property
    def trace(self) -> tuple[int, ...]:
        interposes = self.exposed and self.third_global
        left = interposes and self.timing == "early"
        right = interposes and self.timing != "late"
        left_result, right_result = (41 if left else 17), (41 if right else 29)
        results = (left_result, right_result)
        attempts = (int(not left), int(not right))
        owners = (2 if left else 0, 2 if right else 1)
        first, second = int(self.right_call), int(not self.right_call)
        shared = int(left and right)
        return (
            int(self.third_global),
            0,
            shared,
            results[first],
            results[first],
            results[second],
            attempts[first],
            attempts[second],
            owners[first],
            owners[second],
            shared,
            owners[first],
            owners[second],
            2 * TIMINGS.index(self.timing),
        )


PROFILES = tuple(
    Profile(*axes)
    for axes in product((False, True), (False, True), TIMINGS, (False, True))
)
REPRESENTATIVES = tuple(dict.fromkeys(p.representative for p in PROFILES))
