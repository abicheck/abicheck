# SPDX-License-Identifier: Apache-2.0
"""Two retained virtual bases and one insertion, in both upgrade directions."""

from __future__ import annotations

BASELINE = ("A", "B")
ORDERS = (BASELINE,) + tuple(
    BASELINE[:slot] + ("Extra",) + BASELINE[slot:] for slot in range(3)
)
VALUES = {"A": 10, "B": 20, "Extra": 30}
WITNESSES = ("virtual-base-insertion", "virtual-base-removal")


def width(order: tuple[str, ...]) -> int:
    """One eight-byte vptr and int-sized virtual bases, rounded to eight."""
    return ((8 + 4 * len(order) + 7) // 8) * 8


def cases() -> tuple[tuple[str, int, int], ...]:
    return tuple(
        (f"{name}-{slot}", *pair)
        for slot in range(3)
        for name, pair in zip(WITNESSES, ((0, slot + 1), (slot + 1, 0)), strict=True)
    )


def first_retained_value(old: tuple[str, ...], new: tuple[str, ...]) -> int:
    """The old A conversion uses its original slot, which survives every edit."""
    return VALUES[new[old.index("A")]]
