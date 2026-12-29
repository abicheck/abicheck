# SPDX-License-Identifier: Apache-2.0
"""Presence of two independently accessible RTTI cross-cast targets."""

from __future__ import annotations

from itertools import product

DECLARED = "declared-dynamic-cast"
HIDDEN = "hidden-dynamic-cast"
EXPORTED = "exported-rtti-dynamic-cast"
MODES = (DECLARED, HIDDEN, EXPORTED)
TARGETS = ("Left", "Right")
VALUES = (11, 22)
MASKS = range(4)


def cases() -> tuple[tuple[int, int], ...]:
    return tuple(product(MASKS, MASKS))


def observes(mask: int, index: int) -> int:
    return VALUES[index] if mask & (1 << index) else 0


def lost_targets(old: int, new: int) -> tuple[str, ...]:
    return tuple(
        target
        for i, target in enumerate(TARGETS)
        if observes(old, i) and not observes(new, i)
    )
