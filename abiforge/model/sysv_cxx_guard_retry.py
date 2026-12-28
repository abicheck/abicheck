# SPDX-License-Identifier: Apache-2.0
"""Retry or seal a function-local static after its first initialization throws."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = ("hidden-static-guard-exception-retry",)


@dataclass(frozen=True, slots=True)
class Profile:
    seals: bool
    throws: bool

    @property
    def name(self) -> str:
        return f"{'seal' if self.seals else 'retry'}-{'throws' if self.throws else 'succeeds'}"

    @property
    def representative(self) -> Profile:
        return self if self.throws else Profile(False, False)

    @property
    def trace(self) -> tuple[int, int, int, int]:
        if not self.throws:
            return 73, 73, 73, 1
        if self.seals:
            return -1, -1, -1, 1
        return -1, 73, 73, 2


PROFILES = tuple(Profile(*flags) for flags in product((False, True), repeat=2))
REPRESENTATIVES = tuple(dict.fromkeys(p.representative for p in PROFILES))
