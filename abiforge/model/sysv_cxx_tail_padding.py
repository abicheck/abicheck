# SPDX-License-Identifier: Apache-2.0
"""Independent Itanium tail padding use in two fixed LP64 records."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = ("base-tail-padding-address", "overlapping-member-padding-address")
SHAPE = (16, 16)


@dataclass(frozen=True, slots=True)
class Profile:
    base_reuses: bool
    member_reuses: bool

    @property
    def name(self) -> str:
        base = "reuse" if self.base_reuses else "separate"
        member = "reuse" if self.member_reuses else "separate"
        return f"base-{base}-member-{member}"

    @property
    def base_offset(self) -> int:
        return 1 if self.base_reuses else 8

    @property
    def member_offset(self) -> int:
        return 1 if self.member_reuses else 8


RELEASED = Profile(True, True)
PROFILES = tuple(Profile(*axes) for axes in product((True, False), repeat=2))
