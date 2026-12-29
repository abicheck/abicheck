# SPDX-License-Identifier: Apache-2.0
"""Model a shared local-static object and its guard across two glibc DSOs."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

GUARD = "_ZGVZ7guardedPFivEE5value"
STORAGE = "_ZZ7guardedPFivEE5value"
WITNESSES = ("static-guard-export-removal", "static-guard-namespace-sharing")


@dataclass(frozen=True, slots=True)
class Profile:
    localized: bool
    separate: bool
    right_first: bool

    @property
    def name(self) -> str:
        binding, namespace, order = self.arguments
        return f"{binding}-{namespace}-{order}"

    @property
    def arguments(self) -> tuple[str, str, str]:
        return (
            "local" if self.localized else "unique",
            "separate" if self.separate else "same",
            "right-first" if self.right_first else "left-first",
        )

    @property
    def trace(self) -> tuple[int, ...]:
        first, second = (29, 17) if self.right_first else (17, 29)
        one_guard = not self.localized and not self.separate
        return (
            int(self.separate),
            int(not self.separate),
            first,
            first if one_guard or self.separate else second,
            first if one_guard else second,
            1,
            int(not one_guard),
        )


PROFILES = tuple(Profile(*axes) for axes in product((False, True), repeat=3))
