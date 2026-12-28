# SPDX-License-Identifier: Apache-2.0
"""One optional virtual base reachable through either or both direct branches."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = (
    "indirect-virtual-base-insertion",
    "indirect-virtual-base-removal",
    "indirect-virtual-base-relocation",
)
BRANCHES = ("Left", "Right")
CHANNEL_WIDTH = 40


@dataclass(frozen=True, slots=True)
class Layout:
    name: str
    paths: frozenset[str]

    def bases(self, branch: str) -> list[str]:
        retained = "A" if branch == "Left" else "B"
        return [retained, "Extra"] if branch in self.paths else [retained]

    def width(self, branch: str) -> int:
        # One vptr, one direct int, and one or two virtual-base ints.
        return 24 if branch in self.paths else 16


LAYOUTS = (
    Layout("absent", frozenset()),
    Layout("left", frozenset({"Left"})),
    Layout("right", frozenset({"Right"})),
    Layout("shared", frozenset(BRANCHES)),
)


def cases() -> tuple[tuple[str, Layout, Layout], ...]:
    return tuple(
        (f"{old.name}-to-{new.name}", old, new)
        for old, new in product(LAYOUTS, repeat=2)
    )


def witness(old: Layout, new: Layout) -> str | None:
    if old.paths == new.paths:
        return None
    if old.paths < new.paths:
        return WITNESSES[0]
    if new.paths < old.paths:
        return WITNESSES[1]
    return WITNESSES[2]
