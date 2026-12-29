# SPDX-License-Identifier: Apache-2.0
"""Independent guard and storage preemption by a third DSO."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = ("static-guard-third-provider-preemption",)


@dataclass(frozen=True, slots=True)
class Profile:
    guard_export: bool
    storage_export: bool
    third_global: bool
    right_call: bool

    @property
    def exports(self) -> str:
        return f"{'guard' if self.guard_export else 'no-guard'}-{'storage' if self.storage_export else 'no-storage'}"

    @property
    def arguments(self) -> tuple[str, ...]:
        return (
            "global" if self.third_global else "local",
            "load-left",
            "right-first" if self.right_call else "left-first",
            "guards",
            "third",
        )

    @property
    def name(self) -> str:
        return "-".join((self.exports, self.arguments[0], self.arguments[2]))

    @property
    def trace(self) -> tuple[int, ...]:
        guard = self.guard_export and self.third_global
        storage = self.storage_export and self.third_global
        first, second = (29, 17) if self.right_call else (17, 29)
        return (
            int(self.third_global),
            0,
            int(storage),
            first,
            second if storage and not guard else first,
            (first if storage else 0) if guard else second,
            1,
            int(not guard),
            2 if storage else int(self.right_call),
            2 if storage else int(not self.right_call),
            int(guard),
            2 if guard else int(self.right_call),
            2 if guard else int(not self.right_call),
        )


PROFILES = tuple(Profile(*axes) for axes in product((False, True), repeat=4))
