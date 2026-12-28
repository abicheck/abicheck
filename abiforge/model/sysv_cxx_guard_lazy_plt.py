# SPDX-License-Identifier: Apache-2.0
"""Late function binding during initialization of a local static."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from typing import Literal

WITNESSES = ("static-guard-late-plt-initializer-preemption",)
Mode = Literal["now", "lazy-cold", "lazy-warm"]
MODES: tuple[Mode, ...] = ("now", "lazy-cold", "lazy-warm")


@dataclass(frozen=True, slots=True)
class Profile:
    exposed: bool
    visible: bool
    mode: Mode

    @property
    def exports(self) -> str:
        return "exposed" if self.exposed else "hidden"

    @property
    def arguments(self) -> tuple[str, str]:
        return self.mode, "global" if self.visible else "local"

    @property
    def name(self) -> str:
        return "-".join((self.exports, self.arguments[1], self.mode))

    @property
    def trace(self) -> tuple[int, ...]:
        initial = int(self.mode == "now")
        prior = int(self.mode != "lazy-cold")
        preempted = self.exposed and self.visible and self.mode == "lazy-cold"
        return (
            int(self.visible),
            initial,
            prior,
            prior,
            2 if preempted else 1,
            0,
            0,
            2,
            17 if self.mode == "lazy-warm" else -1,
            41 if preempted else 17,
            41 if preempted else 17,
        )


PROFILES = tuple(
    Profile(*flags) for flags in product((False, True), (False, True), MODES)
)
