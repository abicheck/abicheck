# SPDX-License-Identifier: Apache-2.0
"""Weak versus unique guard and storage in an ordered glibc load scope."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = ("static-guard-gnu-unique-to-weak", "weak-static-guard-load-scope")


@dataclass(frozen=True, slots=True)
class Profile:
    weak: bool
    first_global: bool
    right_load: bool
    right_call: bool

    @property
    def binding(self) -> str:
        return "weak" if self.weak else "unique"

    @property
    def arguments(self) -> tuple[str, str, str]:
        return (
            "global" if self.first_global else "local",
            "load-right" if self.right_load else "load-left",
            "right-first" if self.right_call else "left-first",
        )

    @property
    def name(self) -> str:
        return "-".join((self.binding, *self.arguments))

    @property
    def trace(self) -> tuple[int, ...]:
        shared = self.first_global or not self.weak
        first, second = (29, 17) if self.right_call else (17, 29)
        first_owner = self.right_load if shared else self.right_call
        second_owner = self.right_load if shared else not self.right_call
        return (
            int(self.first_global),
            int(self.right_load),
            int(shared),
            first,
            first,
            first if shared else second,
            1,
            int(not shared),
            int(first_owner),
            int(second_owner),
        )


PROFILES = tuple(Profile(*axes) for axes in product((False, True), repeat=4))
