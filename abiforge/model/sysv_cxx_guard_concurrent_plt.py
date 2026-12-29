# SPDX-License-Identifier: Apache-2.0
"""A waiting guard caller after a versioned PLT initialization or abort."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

from abiforge.model.sysv_cxx_guard_lazy_plt import Mode
from abiforge.model.sysv_cxx_guard_versioned_plt import (
    EXPORTS,
    Exports,
    Profile as VersionedProfile,
)

WITNESSES = ("static-guard-concurrent-versioned-plt-retry",)
MODES: tuple[Mode, ...] = ("now", "lazy-cold")


@dataclass(frozen=True, slots=True)
class Profile:
    exports: Exports
    visible: bool
    mode: Mode
    throws: bool

    @property
    def name(self) -> str:
        return "-".join((self.exports, self.arguments[1], self.mode, self.arguments[2]))

    @property
    def arguments(self) -> tuple[str, ...]:
        return (
            self.mode,
            "global" if self.visible else "local",
            "throws" if self.throws else "succeeds",
        )

    @property
    def trace(self) -> tuple[int, ...]:
        base = VersionedProfile(self.exports, self.visible, self.mode).trace
        prior = base[2]
        selected = base[4]
        value = base[9]
        return (
            int(self.visible),
            prior,
            prior,
            selected,
            selected,
            0,
            0,
            2,
            -1 if self.throws else value,
            value,
            2 if self.throws else 1,
            int(self.throws),
            int(self.throws),
            value,
            value if self.throws else -1,
            selected if self.throws else -1,
            *base[-3:],
        )


PROFILES = tuple(
    Profile(*axes) for axes in product(EXPORTS, (False, True), MODES, (False, True))
)
