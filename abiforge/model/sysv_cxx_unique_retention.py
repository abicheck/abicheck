# SPDX-License-Identifier: Apache-2.0
"""Handle-local lookup and close of one GNU unique template static."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

from abiforge.model.sysv_cxx_unique_static import binding

WITNESSES = ("template-static-gnu-unique-lookup-retention",)


@dataclass(frozen=True, slots=True)
class Profile:
    unique: bool
    lookup: bool

    @property
    def path(self) -> str:
        return "lookup" if self.lookup else "load-only"

    @property
    def name(self) -> str:
        return f"{binding(self.unique)}-{self.path}"

    @property
    def trace(self) -> tuple[int, ...]:
        retained = self.unique and self.lookup
        return (17 if self.lookup else 0, int(retained), 43 if retained else 17)


PROFILES = tuple(Profile(*axes) for axes in product((True, False), (False, True)))
