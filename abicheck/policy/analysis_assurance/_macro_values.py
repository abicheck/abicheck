# SPDX-License-Identifier: Apache-2.0
"""Scope of a comparison of public macros, such as option selectors.

The header pass reads the macros of the public headers. A macro it saw but did
not record, or two inventories taken in different contexts, were not compared:
the report must not read as if they were. An inventory of an older snapshot
holds plain integers only. Nothing here says that a value changed.
"""

from __future__ import annotations

from ...compare.macro_hidden_names import client_names, tag_names
from ...compare.public_macro_constants import (
    differing_through_system,
    has_all_names,
    selector_values,
)
from ...model.macro_definitions import MacroTable
from ...model.public_macro_values import (
    ENVIRONMENT_KEY,
    GUARD_VALUE,
    HEADER_KEY,
    NON_INTEGER_VALUES,
    PRODUCER_KEY,
    SELF_VALUE,
    UNMODELLED_VALUE,
    UNRECORDED_KEY,
)
from ...model.snapshot import AbiSnapshot
from ._unobserved_finding import UnobservedFinding

MACRO_VALUE_DIMENSION = "public macro values"
_CONTEXT = {
    PRODUCER_KEY: "frontend",
    HEADER_KEY: "public header",
    ENVIRONMENT_KEY: "set of macros defined before the headers",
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
                f"{'both sides' if not left and not right else 'one side'} (it "
                "needs a header parse that shows every public header)"
            )
        return []
    differing = [
        text
        for key, text in _CONTEXT.items()
        if not left.get(key) or left[key] != right.get(key)
    ]
    if left.get(UNRECORDED_KEY) != right.get(UNRECORDED_KEY):
        differing.append(
            "set of macros in the headers they include, too large to record"
        )
    if differing:
        return _note(f"the two inventories have a different {', '.join(differing)}")
    if has_all_names(old, new):
        unread = {n for n, v in left.items() if v == UNMODELLED_VALUE}
        unread |= {n for n in left if right.get(n) == UNMODELLED_VALUE}
        if unread:
            return _unread(sorted(unread), "have no recorded definition on both sides")
        if through := differing_through_system(old, new):
            return _unread(through, "expand through a system header that differs")
        return _unread(_changed_elsewhere(left, right), "differ in an included header")
    after = selector_values(new)
    hidden = {
        name
        for name in client_names(old).calls.keys() | tag_names(old)
        if name not in left and right.get(name, SELF_VALUE) != SELF_VALUE
    }
    names = sorted(
        hidden
        | {
            name
            for name, before in selector_values(old).items()
            if before != GUARD_VALUE
            and (
                before == UNMODELLED_VALUE
                # A macro that named a declaration now hides it.
                or (before == SELF_VALUE and after.get(name, before) != before)
                # A macro without a known value, also one that hides an enumerator.
                or (before != after.get(name) and after.get(name) in NON_INTEGER_VALUES)
            )
        }
    )
    return _unread(names, "have no plain integer value on both sides")


def _changed_elsewhere(left: dict[str, str], right: dict[str, str]) -> list[str]:
    """Macros a client also gets from headers the public one includes."""
    before, after = MacroTable(left), MacroTable(right)
    return sorted(
        name
        for name in before.included_names()
        if before.context(name) != after.context(name)
    )


def _unread(names: list[str], why: str) -> list[UnobservedFinding]:
    if not names:
        return []
    sample = ", ".join(ascii(name[:100]) for name in names[:3])
    return _note(
        f"{len(names)} macro or declared name(s) of the old header ({sample}) {why}"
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
