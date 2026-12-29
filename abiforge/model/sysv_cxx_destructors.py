# SPDX-License-Identifier: Apache-2.0
"""The destructor export, virtual cleanup, and deallocation observations."""

from __future__ import annotations

from itertools import product

EXPORT_WITNESSES = (
    "deleting-destructor-export",
    "complete-destructor-export",
    "base-destructor-export",
)
HIDDEN_WITNESSES = ("hidden-placement-cleanup", "hidden-virtual-deallocation")
SYMBOLS = tuple(f"_ZN7DerivedD{n}Ev" for n in range(3))
MASKS = range(8)
POLICIES = tuple(product((False, True), repeat=2))


def exports(mask: int) -> tuple[int, ...]:
    return tuple((mask >> index) & 1 for index in range(len(SYMBOLS)))


def policy_name(omitted: bool, deferred: bool) -> str:
    return f"{'omitted' if omitted else 'cleanup'}-{'deferred' if deferred else 'immediate'}"


def traces(omitted: bool, deferred: bool) -> tuple[int, int, int, int, int, int]:
    """Placement and heap traces, followed by the size and leaf audits."""
    # The placement path has no deallocation. Leaf exercises the base
    # variant in Derived before the most-derived virtual base is destroyed.
    return (
        21 if omitted else 321,
        3215 if deferred else 3214,
        0,
        24,
        83215 if deferred else 83214,
        24,
    )
