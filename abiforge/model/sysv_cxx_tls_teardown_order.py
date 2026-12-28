# SPDX-License-Identifier: Apache-2.0
"""One TLS destructor from each of two C++ DSOs in one worker."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = (
    "hidden-cross-dso-tls-destructor-membership",
    "hidden-cross-dso-tls-destructor-order",
)


@dataclass(frozen=True, slots=True)
class Profile:
    left_registered: bool
    left_first: bool

    @property
    def name(self) -> str:
        setup = "left-first" if self.left_first else "right-first"
        return f"{'both' if self.left_registered else 'right-only'}-{setup}"

    @property
    def events(self) -> tuple[int, ...]:
        if not self.left_registered:
            return (2,)
        return (2, 1) if self.left_first else (1, 2)

    @property
    def representative(self) -> Profile:
        return self if self.left_registered else Profile(False, True)


RELEASED = Profile(True, True)
PROFILES = tuple(Profile(*args) for args in product((True, False), repeat=2))
REPRESENTATIVES = tuple(dict.fromkeys(profile.representative for profile in PROFILES))
