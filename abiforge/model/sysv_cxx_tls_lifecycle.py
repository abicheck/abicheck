# SPDX-License-Identifier: Apache-2.0
"""Two independent promises of a fixed C++ Linux TLS client."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = ("hidden-tls-initial-value", "hidden-tls-thread-exit-callback")


@dataclass(frozen=True, slots=True)
class Profile:
    initial_value: int
    delivers_callback: bool

    @property
    def name(self) -> str:
        return f"{self.initial_value}-{'deliver' if self.delivers_callback else 'omit'}"

    @property
    def observations(self) -> tuple[int, int]:
        return self.initial_value, int(self.delivers_callback)


PROFILES = tuple(Profile(*args) for args in product((17, 29), (True, False)))
RELEASED = PROFILES[0]
