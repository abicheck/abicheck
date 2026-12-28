# SPDX-License-Identifier: Apache-2.0
"""First access to a TLS child during another TLS destructor."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = (
    "hidden-reentrant-tls-destructor-registration",
    "hidden-reentrant-tls-destructor-order",
)


@dataclass(frozen=True, slots=True)
class Profile:
    spawn: bool
    warm: bool

    @property
    def name(self) -> str:
        return f"{'spawn' if self.spawn else 'skip'}-{'warm' if self.warm else 'cold'}"

    @property
    def representative(self) -> Profile:
        return Profile(True, True) if self.warm else self

    @property
    def events(self) -> tuple[int, ...]:
        if self.warm:
            return 5, 2, 4, 1, 3
        return (2, 5, 4, 3, 1) if self.spawn else (2, 4, 1)


RELEASED = Profile(True, False)
PROFILES = tuple(Profile(*flags) for flags in product((True, False), (False, True)))
REPRESENTATIVES = tuple(dict.fromkeys(p.representative for p in PROFILES))
