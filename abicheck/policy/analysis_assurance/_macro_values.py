# SPDX-License-Identifier: Apache-2.0
"""Scope of a comparison of public macros, such as option selectors.

The header pass evaluates only plain integer replacements in one public
header. A macro it saw but did not evaluate, or two inventories taken in
different contexts, were not compared: the report must not read as if they
were. Nothing here says that a value changed.
"""

from __future__ import annotations

from ...compare.public_macro_constants import selector_values
from ...model.public_macro_values import (
    ENVIRONMENT_KEY,
    GUARD_VALUE,
    HEADER_KEY,
    NON_INTEGER_VALUES,
    PRODUCER_KEY,
    SELF_VALUE,
    UNMODELLED_VALUE,
)
from ...model.snapshot import AbiSnapshot
from ...model.surface_facts import is_header_declared
from ._unobserved_finding import UnobservedFinding

MACRO_VALUE_DIMENSION = "public macro values"
_CONTEXT = {
    PRODUCER_KEY: "frontend",
    HEADER_KEY: "public header",
    ENVIRONMENT_KEY: "set of macros defined outside that header",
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
    after = selector_values(new)
    hidden = {
        name
        for name in _declared_names(old)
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
    if not names:
        return []
    sample = ", ".join(ascii(name[:100]) for name in names[:3])
    return _note(
        f"{len(names)} macro or declared name(s) of the old header ({sample}) "
        "have no plain integer value on both sides"
    )


def _declared_names(snapshot: AbiSnapshot) -> set[str]:
    """Names a client of the header writes, which a macro would replace.

    An enumerator is not one: :func:`selector_values` covers it."""
    d = snapshot.declarations
    names = {f.name for f in d.functions if is_header_declared(f)}
    names |= {v.name for v in d.variables if is_header_declared(v)}
    names.update((record.name for record in d.types), (enum.name for enum in d.enums))
    return {name for name in names.union(d.typedefs) if name.isidentifier()}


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
