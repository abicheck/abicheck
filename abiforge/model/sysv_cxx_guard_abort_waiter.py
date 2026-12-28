# SPDX-License-Identifier: Apache-2.0
"""Model a caller requesting a static guard before the first initializer throws."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = ("hidden-static-guard-abort-with-waiter",)


@dataclass(frozen=True, slots=True)
class Profile:
    seal: bool
    throws: bool

    @property
    def name(self) -> str:
        return f"{self.policy}-{self.schedule}"

    @property
    def policy(self) -> str:
        return "seal" if self.seal else "retry"

    @property
    def schedule(self) -> str:
        return "throws" if self.throws else "succeeds"

    @property
    def representative(self) -> Profile:
        return self if self.throws else Profile(False, False)

    @property
    def trace(self) -> tuple[int, ...]:
        retry = self.throws and not self.seal
        cached = -1 if self.throws and self.seal else 73
        return (
            -1 if self.throws else 73,
            cached,
            cached,
            1 + int(retry),
            int(retry),
            0,
            int(retry),
        )


PROFILES = tuple(Profile(*axes) for axes in product((False, True), repeat=2))
REPRESENTATIVES = tuple(dict.fromkeys(p.representative for p in PROFILES))
