# SPDX-License-Identifier: Apache-2.0
"""A retained versioned call through a provider that itself has a version need."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from typing import Literal

WITNESSES = ("static-guard-transitive-version-needs-only-provider",)
Fallback = Literal["retained", "needs-only", "wrong-node"]
Aux = Literal["retained", "plain", "hole", "wrong-node"]
FALLBACKS: tuple[Fallback, ...] = ("retained", "needs-only", "wrong-node")
AUXES: tuple[Aux, ...] = ("retained", "plain", "hole", "wrong-node")


@dataclass(frozen=True, slots=True)
class Profile:
    fallback: Fallback
    aux: Aux
    lazy: bool

    @property
    def name(self) -> str:
        return f"{self.fallback}/{self.aux}/{'lazy' if self.lazy else 'now'}"

    @property
    def representative(self) -> Profile:
        if 0 < self.trace[1] <= 2:
            return Profile(self.fallback, self.aux, False)
        return self

    @property
    def trace(self) -> tuple[int, int, int, int, int]:
        # Loaded, failure, result, resolved seed owner, seed PLT owner before call.
        if self.fallback == "wrong-node":
            return 0, 1, -1, -1, -1
        if self.aux == "wrong-node":
            return 0, 2, -1, -1, -1
        if self.aux == "hole":
            return (1, 4, -1, -1, 0) if self.lazy else (0, 3, -1, -1, -1)
        return 1, 0, 17, 1, 0 if self.lazy else 1

    @property
    def startup(self) -> tuple[int, int, int, int, int]:
        # Main entered, failure, result, fallback warning, auxiliary warning.
        loaded, failure, value, *_ = Profile(self.fallback, self.aux, True).trace
        return (
            loaded,
            failure,
            value,
            int(self.fallback == "needs-only"),
            int(self.aux == "plain"),
        )


PROFILES = tuple(Profile(*axes) for axes in product(FALLBACKS, AUXES, (False, True)))
REPRESENTATIVES = tuple(dict.fromkeys(p.representative for p in PROFILES))
