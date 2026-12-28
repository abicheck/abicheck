# SPDX-License-Identifier: Apache-2.0
"""Bounded Itanium member-pointer values on one SysV AMD64 hierarchy."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum, StrEnum
from itertools import product

WITNESSES = (
    "declared-member-pointer-base-adjustment",
    "hidden-data-member-pointer",
    "hidden-function-member-pointer",
)


class Data(IntEnum):
    NULL = 0
    LEFT = 1
    RIGHT = 2


class Method(IntEnum):
    NULL = 0
    DIRECT = 1
    VIRTUAL = 2


class Layout(StrEnum):
    LEFT_FIRST = "left-first"
    RIGHT_FIRST = "right-first"

    @property
    def order(self) -> tuple[str, str]:
        return ("Left", "Right") if self == self.LEFT_FIRST else ("Right", "Left")

    @property
    def right_offset(self) -> int:
        return 16 if self == self.LEFT_FIRST else 0


@dataclass(frozen=True, slots=True)
class Selection:
    data: Data
    method: Method

    @property
    def name(self) -> str:
        return f"{self.data.name.lower()}-{self.method.name.lower()}"

    @property
    def results(self) -> tuple[int, int]:
        return ((0, 11, 29)[self.data], (0, 329, 229)[self.method])

    def encoding(self, layout: Layout) -> tuple[int, int, int, int]:
        right = layout.right_offset
        return (
            (-1, 24 - right, 8 + right)[self.data],
            int(self.method),
            right if self.method else 0,
            int(self.method == Method.VIRTUAL),
        )


SELECTIONS = tuple(Selection(d, m) for d, m in product(Data, Method))
RELEASED = Selection(Data.RIGHT, Method.VIRTUAL)
