# SPDX-License-Identifier: Apache-2.0
"""SysV register and record observations for the two Itanium member-pointer widths."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = ("member-pointer-parameter-width", "stored-member-pointer-offsets")


@dataclass(frozen=True, slots=True)
class Layout:
    method_parameter: bool
    method_first: bool

    @property
    def name(self) -> str:
        parameter = "method" if self.method_parameter else "data"
        first = "method" if self.method_first else "data"
        return f"{parameter}-arg-{first}-first"

    @property
    def field_offsets(self) -> tuple[int, int]:
        """Bits, in semantic data/method field order."""
        return (128, 0) if self.method_first else (0, 64)


LAYOUTS = tuple(Layout(p, s) for p, s in product((False, True), repeat=2))


def representative(old: Layout, new: Layout) -> tuple[Layout, Layout]:
    """Retain the direction of changed axes, reset both sides of each unchanged axis."""
    parameter = old.method_parameter != new.method_parameter
    storage = old.method_first != new.method_first
    return (
        Layout(parameter and old.method_parameter, storage and old.method_first),
        Layout(parameter and new.method_parameter, storage and new.method_first),
    )


def case_name(old: Layout, new: Layout) -> str:
    return f"{old.name}-to-{new.name}"


def observations(old: Layout, new: Layout) -> tuple[int, int, int, int]:
    marker = 173
    pressure = 173
    if old.method_parameter != new.method_parameter:
        marker, pressure = (16, 1) if old.method_parameter else (197, 24)
    field, method_word = 24, 1
    if old.method_first != new.method_first:
        field, method_word = (1, 16) if old.method_first else (16, 24)
    return marker, field, pressure, method_word
