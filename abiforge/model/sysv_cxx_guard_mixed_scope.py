# SPDX-License-Identifier: Apache-2.0
"""Independently weakened guard and object relocations in two glibc DSOs."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

from abiforge.model.sysv_cxx_guard_weak_scope import Profile as UniformProfile

WITNESSES = ("mixed-static-guard-load-scope",)


@dataclass(frozen=True, slots=True)
class Profile:
    left_weak: bool
    right_weak: bool
    first_global: bool
    right_load: bool
    right_call: bool

    @property
    def binding(self) -> str:
        left = "weak" if self.left_weak else "unique"
        right = "weak" if self.right_weak else "unique"
        return f"{left}-{right}"

    @property
    def uniform(self) -> UniformProfile:
        return UniformProfile(
            self.left_weak or self.right_weak,
            self.first_global,
            self.right_load,
            self.right_call,
        )

    @property
    def arguments(self) -> tuple[str, ...]:
        return (*self.uniform.arguments, "guards")

    @property
    def name(self) -> str:
        return "-".join((self.binding, *self.uniform.arguments))

    @property
    def trace(self) -> tuple[int, ...]:
        storage = self.uniform.trace
        return (*storage, storage[2], storage[8], storage[9])


PROFILES = tuple(Profile(*axes) for axes in product((False, True), repeat=5))
