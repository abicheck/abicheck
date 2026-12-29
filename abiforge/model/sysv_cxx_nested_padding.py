# SPDX-License-Identifier: Apache-2.0
"""Tail padding across a base and two forms of outer containment."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = ("nested-base-tail-padding", "nested-overlapping-member-tail-padding")
SHAPES = ((16, 16), (32, 32), (32, 32))
RECORDS = ("Middle", "OuterBase", "OuterMember")


@dataclass(frozen=True, slots=True)
class Profile:
    prefix_reuses: bool
    member_overlaps: bool

    @property
    def name(self) -> str:
        prefix = "reuse" if self.prefix_reuses else "separate"
        member = "overlap" if self.member_overlaps else "ordinary"
        return f"prefix-{prefix}-member-{member}"

    @property
    def offsets(self) -> tuple[int, int, int]:
        inner = 1 if self.prefix_reuses else 8
        return inner, inner + 1, inner + 1 if self.member_overlaps else 16

    @property
    def geometry(self) -> tuple[int, ...]:
        return tuple(
            value
            for (size, alignment), offset in zip(SHAPES, self.offsets, strict=True)
            for value in (size, alignment, offset)
        )


RELEASED = Profile(True, True)
PROFILES = tuple(Profile(*axes) for axes in product((True, False), repeat=2))
