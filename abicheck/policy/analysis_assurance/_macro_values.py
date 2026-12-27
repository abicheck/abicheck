# SPDX-License-Identifier: Apache-2.0
"""Scope of a comparison of public macros, such as option selectors.

The header pass reads the macros of the public headers. A macro it saw but did
not record, one that depends on a different environment, or two inventories taken
in different contexts, were not compared: the report must not read as if they
were. An inventory of an older snapshot
holds plain integers only. Nothing here says that a value changed.
"""

from __future__ import annotations

from ...compare.macro_environment import differing_through_environment
from ...compare.macro_hidden_names import client_names, tag_names
from ...compare.public_macro_constants import (
    differing_through_system,
    has_all_names,
    selector_values,
)
from ...model.macro_definitions import MacroTable
from ...model.public_macro_values import (
    ENVIRONMENT_KEY,
    FORMAT_KEY,
    GUARD_VALUE,
    HEADER_KEY,
    NON_INTEGER_VALUES,
    PRODUCER_KEY,
    SELF_VALUE,
    UNMODELLED_VALUE,
    UNRECORDED_KEY,
    client_macros,
    incomparable_context,
)
from ...model.snapshot import AbiSnapshot
from ._unobserved_finding import UnobservedFinding

MACRO_VALUE_DIMENSION = "public macro values"
_CONTEXT = {
    FORMAT_KEY: "layout version",
    PRODUCER_KEY: "frontend",
    HEADER_KEY: "public header",
    ENVIRONMENT_KEY: "set of macros defined before the headers",
    UNRECORDED_KEY: "set of macros in the headers they include, too large to record",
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
    if differing := incomparable_context(left, right):
        texts = ", ".join(_CONTEXT[key] for key in differing)
        return _note(f"the two inventories have a different {texts}")
    outside = differing_through_environment(left, right)
    elsewhere = _changed_elsewhere(left, right)
    left, right = client_macros(left), client_macros(right)
    reasons = [(outside, "depend on a compiler or an option that differs")]
    if has_all_names(old, new):
        unread = {n for n, v in left.items() if v == UNMODELLED_VALUE}
        declared = client_names(old).calls.keys() | tag_names(old)
        # A name only the new side has is one of the old header when that
        # declares it.
        unread |= {
            n for n in left.keys() | declared if right.get(n) == UNMODELLED_VALUE
        }
        reasons += [
            (sorted(unread), "have no recorded definition on both sides"),
            (
                differing_through_system(old, new),
                "expand through a system header that differs",
            ),
            (elsewhere, "differ in an included header"),
        ]
    else:
        names = _no_plain_integer(old, new, left, right)
        reasons.append((names, "have no plain integer value on both sides"))
    return _unread(reasons)


def _no_plain_integer(
    old: AbiSnapshot, new: AbiSnapshot, left: dict[str, str], right: dict[str, str]
) -> list[str]:
    """What an inventory of plain integers leaves out."""
    after = selector_values(new)
    hidden = {
        name
        for name in client_names(old).calls.keys() | tag_names(old)
        if name not in left and right.get(name, SELF_VALUE) != SELF_VALUE
    }
    return sorted(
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


def _changed_elsewhere(left: dict[str, str], right: dict[str, str]) -> list[str]:
    """Macros a client also gets from headers the public one includes."""
    before, after = MacroTable(left), MacroTable(right)
    return sorted(
        name
        for name in before.included_names()
        if before.context(name) != after.context(name)
    )


def _unread(reasons: list[tuple[list[str], str]]) -> list[UnobservedFinding]:
    """One note. A name counts for the first reason that has it."""
    said: list[str] = []
    seen: set[str] = set()
    for found, why in reasons:
        names = [name for name in found if name not in seen]
        seen.update(names)
        if names:
            sample = ", ".join(ascii(name[:100]) for name in names[:3])
            what = f"{len(names)} macro or declared name(s) of the old header"
            said.append(f"{what} ({sample}) {why}")
    return _note("; ".join(said)) if said else []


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
