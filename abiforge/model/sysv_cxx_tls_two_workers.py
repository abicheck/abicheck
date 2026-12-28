# SPDX-License-Identifier: Apache-2.0
"""Ordered worker exit and TLS retention after closing a shared provider."""

from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import product

WITNESSES = ("hidden-tls-two-worker-close-and-reload",)

ARTIFACTS = tuple(product(range(4), (False, True)))


@dataclass(frozen=True, slots=True)
class Profile:
    mask: int
    nodelete: bool
    second_first: bool

    @property
    def name(self) -> str:
        return (
            f"{self.artifact}/{'second-first' if self.second_first else 'first-first'}"
        )

    @property
    def artifact(self) -> str:
        return f"mask-{self.mask}-{'nodelete' if self.nodelete else 'unloadable'}"

    @property
    def representative(self) -> Profile:
        return self if self.mask else replace(self, second_first=False)

    @property
    def trace(self) -> tuple[int, ...]:
        first, last = (2, 1) if self.second_first else (1, 2)
        held = bool(self.mask) or self.nodelete
        close = 0 if held else 3
        joined_first = close * 10 + first if self.mask & first else close
        held_after_first = self.nodelete or bool(self.mask & last)
        probed_first = (
            joined_first * 10 + 3 if held and not held_after_first else joined_first
        )
        joined_last = probed_first * 10 + last if self.mask & last else probed_first
        probed_last = (
            joined_last * 10 + 3
            if held_after_first and not self.nodelete
            else joined_last
        )
        return (
            close,
            int(held),
            joined_first,
            int(held),
            probed_first,
            int(held_after_first),
            joined_last,
            int(held_after_first),
            probed_last,
            int(self.nodelete),
            int(self.nodelete),
        )

    @property
    def changed(self) -> bool:
        return self.trace != Profile(3, False, self.second_first).trace


PROFILES = tuple(Profile(*axes, order) for axes in ARTIFACTS for order in (False, True))
REPRESENTATIVES = tuple(dict.fromkeys(p.representative for p in PROFILES))
