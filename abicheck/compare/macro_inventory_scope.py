# SPDX-License-Identifier: Apache-2.0
"""Whether two public macro inventories describe the same thing.

A leaf: the macro detector registers with the detector registry, while the
registry's own refinement of constant forms needs these two answers.
"""

from __future__ import annotations

from ..model.public_macro_values import (
    DEPENDENCY_PREFIX,
    ENVIRONMENT_PREFIX,
    FORMAT_KEY,
    HEADER_KEY,
    HEADER_SEPARATOR,
    PRODUCER_KEY,
)


def incomparable_context(left: dict[str, str], right: dict[str, str]) -> list[str]:
    """The context keys that stop any comparison of two inventories."""
    differing = [
        key
        for key in (FORMAT_KEY, PRODUCER_KEY)
        if not left.get(key) or left[key] != right.get(key)
    ]
    # A header split or a new header keeps some listed name. Two sets with no
    # name in common need not describe the same interface.
    shared = {*left.get(HEADER_KEY, "").split(HEADER_SEPARATOR)} & {
        *right.get(HEADER_KEY, "").split(HEADER_SEPARATOR)
    }
    return differing if shared - {""} else [*differing, HEADER_KEY]


def environment_differs(name: str, left: dict[str, str], right: dict[str, str]) -> bool:
    """Whether *name* depends on an outside macro that differs between the
    runs. The headers do not own such a difference."""
    outside = {
        dependency
        for side in (left, right)
        for dependency in side.get(DEPENDENCY_PREFIX + name, "").split()
    }
    return any(
        left[key] != right[key]
        for key in (ENVIRONMENT_PREFIX + dependency for dependency in outside)
        if key in left and key in right
    )
