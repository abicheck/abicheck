# SPDX-License-Identifier: Apache-2.0
"""Two pending C++ guard requests and a bounded number of failed initializers."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = ("hidden-static-guard-repeated-abort-with-waiters",)


@dataclass(frozen=True, slots=True)
class Profile:
    seal: bool
    failures: int

    @property
    def name(self) -> str:
        return f"{self.policy}-{self.schedule}"

    @property
    def policy(self) -> str:
        return "seal" if self.seal else "retry"

    @property
    def schedule(self) -> str:
        return f"{self.failures}-failures"

    @property
    def representative(self) -> Profile:
        if self.failures == 0:
            return Profile(False, 0)
        return Profile(True, 1) if self.seal else self

    @property
    def trace(self) -> tuple[int, ...]:
        if self.failures == 0:
            return 73, 73, 0, 73, 0, 73, 1, 0, 2
        if self.seal:
            return -1, -1, 0, -1, 0, -1, 1, 0, 2
        if self.failures == 1:
            return -1, 73, 0, 73, 1, 73, 2, 1, 2
        return -1, -1, 1, 73, 1, 73, 3, 2, 2


PROFILES = tuple(Profile(*axes) for axes in product((False, True), (0, 1, 2)))
REPRESENTATIVES = tuple(dict.fromkeys(p.representative for p in PROFILES))
