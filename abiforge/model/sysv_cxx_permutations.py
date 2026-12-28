# SPDX-License-Identifier: Apache-2.0
"""Finite three-position C++ ABI edit space on SysV AMD64."""

from __future__ import annotations

from itertools import permutations

EMPTY_BASE_FAMILY = "empty-base-addresses"
EMPTY_BASE_GEOMETRY = (4, 4, 0)
FAMILIES = (
    "virtual-slots",
    "base-offsets",
    "virtual-base-offsets",
    "virtual-diamond-offsets",
    EMPTY_BASE_FAMILY,
)
POSITIONS = (0, 1, 2)
ORDERS = tuple(permutations(POSITIONS))
SELECTORS = (0, 1)
VALUES = (10, 20, 30)


def reconstruct(sample: tuple[int, ...]) -> tuple[int, ...]:
    """The remaining selector is forced by the three distinct targets."""
    if len(sample) != len(SELECTORS) or len(set(sample)) != len(SELECTORS):
        raise ValueError(f"not a two-position permutation sample: {sample}")
    remaining = set(VALUES).difference(sample)
    if len(remaining) != 1:
        raise ValueError(f"unknown target in permutation sample: {sample}")
    return (*sample, remaining.pop())
