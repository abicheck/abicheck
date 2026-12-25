# SPDX-License-Identifier: Apache-2.0
"""Scope of a comparison of public macros, such as option selectors.

A macro whose replacement has no evaluated value, one that depends on a
different environment, or two inventories taken in different contexts, were not
compared: the report must not read as if they were. Nothing here says that a
value changed.
"""

from __future__ import annotations

from ...compare.macro_inventory_scope import environment_differs, incomparable_context
from ...compare.public_macro_constants import (
    declared_names,
    selector_values,
    unverified_macros,
)
from ...model.public_macro_values import (
    FORMAT_KEY,
    HEADER_KEY,
    PRODUCER_KEY,
    SELF_VALUE,
    is_integer_value,
)
from ...model.snapshot import AbiSnapshot
from ._unobserved_finding import UnobservedFinding

MACRO_VALUE_DIMENSION = "public macro values"
_CONTEXT = {
    FORMAT_KEY: "layout version",
    PRODUCER_KEY: "frontend",
    HEADER_KEY: "public header",
}


def macro_value_findings(
    old: AbiSnapshot | None, new: AbiSnapshot
) -> list[UnobservedFinding]:
    """One informational note, or none. Never a change claim."""
    if old is None or not (old.from_headers and new.from_headers):
        return []
    left, right = old.public_macro_constants, new.public_macro_constants
    if not left or not right:
        if old.language_profile == new.language_profile == "c":
            return _note(
                "no inventory was recorded on "
                f"{'both sides' if not left and not right else 'one side'}"
            )
        return []
    if differing := incomparable_context(left, right):
        texts = ", ".join(_CONTEXT[key] for key in differing)
        return _note(f"the two inventories have a different {texts}")
    # A name that no macro replaced before, and that a new one now hides.
    before, after = selector_values(old), selector_values(new)
    unreplaced = {name for name in left if left[name] == SELF_VALUE}
    unreplaced |= (declared_names(old) | before.keys()) - left.keys()
    hidden = {n for n in unreplaced if right.get(n, SELF_VALUE) != SELF_VALUE}
    # The enumerator comparison has both values of these.
    compared = {
        name
        for name in before.keys() & after.keys()
        if SELF_VALUE in (left.get(name, SELF_VALUE), right.get(name))
        and is_integer_value(before[name])
        and is_integer_value(after[name])
        and not environment_differs(name, left, right)
    }
    names = sorted(hidden.union(unverified_macros(old, new)) - compared)
    if not names:
        return []
    sample = ", ".join(ascii(name[:100]) for name in names[:3])
    return _note(
        f"{len(names)} macro or declared name(s) of the old header ({sample}) "
        "could not be compared"
    )


def _note(why: str) -> list[UnobservedFinding]:
    return [
        UnobservedFinding(
            MACRO_VALUE_DIMENSION,
            "new",
            f"Public macro values unverified: {why}. A changed or removed "
            "selector would not be reported. Compare with --sources, or "
            "compile old clients against both headers.",
            lowers_status=False,
        )
    ]
