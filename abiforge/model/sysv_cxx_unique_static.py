# SPDX-License-Identifier: Apache-2.0
"""Vague linkage of a template static in two bounded glibc scopes."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

SYMBOL = "_ZN7CounterILi7EE5valueE"
SIDES = ("left", "right")
WITNESSES = ("template-static-gnu-unique-binding", "template-static-namespace-sharing")


@dataclass(frozen=True, slots=True)
class Profile:
    left_unique: bool
    right_unique: bool
    separate: bool

    @property
    def scope(self) -> str:
        return "separate" if self.separate else "same"

    @property
    def name(self) -> str:
        return f"{binding(self.left_unique)}-{binding(self.right_unique)}-{self.scope}"

    @property
    def observed(self) -> tuple[int, ...]:
        shared = not self.separate and self.left_unique and self.right_unique
        return int(self.separate), int(shared), 17, 17, 59 if shared else 41, 59


def binding(unique: bool) -> str:
    return "unique" if unique else "weak"


PROFILES = tuple(
    Profile(*axes) for axes in product((True, False), (True, False), (False, True))
)
