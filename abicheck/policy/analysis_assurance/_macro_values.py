# SPDX-License-Identifier: Apache-2.0
"""Scope of a comparison of public macros, such as option selectors.

The header pass evaluates only plain integer replacements in one public
header. A macro it saw but did not evaluate, or two inventories taken in
different contexts, were not compared: the report must not read as if they
were. Nothing here says that a value changed.
"""

from __future__ import annotations

from ...model.public_macro_values import UNMODELLED_VALUE
from ...model.snapshot import AbiSnapshot
from ._unobserved_finding import UnobservedFinding

MACRO_VALUE_DIMENSION = "public macro values"
_CONTEXT = {
    "@producer": "frontend",
    "@header": "public header",
    "@environment": "set of macros defined outside that header",
}


def macro_value_findings(
    old: AbiSnapshot | None, new: AbiSnapshot
) -> list[UnobservedFinding]:
    """One informational note, or none. Never a change claim."""
    if old is None or not (old.from_headers and new.from_headers):
        return []
    left, right = old.public_macro_constants, new.public_macro_constants
    if not left or not right:
        if old.language_profile == new.language_profile == "c" and old.elf and new.elf:
            return _note(
                "no inventory was recorded on "
                f"{'both sides' if not left and not right else 'one side'} (it "
                "covers a single public header)"
            )
        return []
    differing = [
        text
        for key, text in _CONTEXT.items()
        if not left.get(key) or left[key] != right.get(key)
    ]
    if differing:
        return _note(f"the two inventories have a different {', '.join(differing)}")
    names = sorted(
        name
        for name in left
        if name.isidentifier() and UNMODELLED_VALUE in (left[name], right.get(name))
    )
    if not names:
        return []
    sample = ", ".join(ascii(name[:100]) for name in names[:3])
    return _note(
        f"{len(names)} macro(s) of the old header ({sample}) have no plain "
        "integer value on both sides"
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
