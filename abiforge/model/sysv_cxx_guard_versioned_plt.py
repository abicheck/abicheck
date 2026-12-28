# SPDX-License-Identifier: Apache-2.0
"""Version matching when a late PLT provider can supply a static initializer."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from typing import Literal

from abiforge.model.sysv_cxx_guard_lazy_plt import (
    MODES,
    Mode,
    Profile as UnversionedProfile,
)

WITNESSES = ("static-guard-versioned-late-plt-preemption",)
Exports = Literal["hidden", "wrong", "matching", "dual"]
EXPORTS: tuple[Exports, ...] = ("hidden", "wrong", "matching", "dual")


@dataclass(frozen=True, slots=True)
class Profile:
    exports: Exports
    visible: bool
    mode: Mode

    @property
    def matches(self) -> bool:
        return self.exports in ("matching", "dual")

    @property
    def arguments(self) -> tuple[str, ...]:
        return (
            *UnversionedProfile(self.matches, self.visible, self.mode).arguments,
            "versioned",
        )

    @property
    def name(self) -> str:
        return "-".join((self.exports, self.arguments[1], self.mode))

    @property
    def trace(self) -> tuple[int, ...]:
        runtime = UnversionedProfile(self.matches, self.visible, self.mode).trace
        default = (
            73 if self.exports in ("wrong", "dual") else 41 if self.matches else -1
        )
        return (
            *runtime,
            default,
            41 if self.matches else -1,
            73 if self.exports in ("wrong", "dual") else -1,
        )


PROFILES = tuple(Profile(*flags) for flags in product(EXPORTS, (False, True), MODES))
