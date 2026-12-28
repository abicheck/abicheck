# SPDX-License-Identifier: Apache-2.0
"""Bounded glibc scopes for a frozen client that opens two TLS providers."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = ("elf-tls-dlopen-scope-and-promotion",)
SCOPES = ("local", "global", "early", "late")


@dataclass(frozen=True, slots=True)
class Profile:
    scope: str
    symbolic: bool

    @property
    def mode(self) -> str:
        return "symbolic" if self.symbolic else "default"

    @property
    def name(self) -> str:
        return f"{self.scope}-{self.mode}"

    @property
    def representative(self) -> Profile:
        return Profile("global" if self.scope == "early" else self.scope, self.symbolic)

    @property
    def observed(self) -> tuple[int, ...]:
        before = int(self.scope in {"global", "early"})
        after = int(self.scope != "local")
        if before and not self.symbolic:
            return before, after, 1, 17, 17, 59, 59
        return before, after, 0, 17, 29, 41, 59

    @property
    def changed(self) -> bool:
        return self.observed != Profile(self.scope, False).observed


PROFILES = tuple(
    Profile(scope, symbolic) for scope, symbolic in product(SCOPES, (False, True))
)
# Preserve diagnostic classes even when two modes share the same native trace.
REPRESENTATIVES = tuple(dict.fromkeys(profile.representative for profile in PROFILES))
