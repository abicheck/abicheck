# SPDX-License-Identifier: Apache-2.0
"""Compare successful single-header inventories under the same predefines."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..detector_registry import registry
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.public_macro_values import CONTEXT_KEYS, SELF_VALUE

if TYPE_CHECKING:
    from ..model import AbiSnapshot


def _comparable(old: AbiSnapshot, new: AbiSnapshot) -> tuple[bool, str | None]:
    left, right = old.public_macro_constants, new.public_macro_constants
    if (
        not left
        or not right
        or any(not left.get(key) or left[key] != right.get(key) for key in CONTEXT_KEYS)
    ):
        return False, "requires comparable public macro inventories on both sides"
    return True, None


def selector_values(snapshot: AbiSnapshot) -> dict[str, str]:
    """What an unscoped C name reads as in a client: its enumeration constant,
    unless a macro replaces it. ``#define NAME NAME`` replaces nothing."""
    values = {
        member.name: str(member.value)
        for enum in snapshot.declarations.enums
        if enum.is_scoped is not True and "::" not in (enum.qualified_name or "")
        for member in enum.members
    }
    for name, value in (snapshot.public_macro_constants or {}).items():
        if name.isidentifier() and not (value == SELF_VALUE and name in values):
            values[name] = value
    return values


def _is_integer(value: str) -> bool:
    return value.lstrip("-").isdecimal()


def _value_changed(name: str, before: str, after: str, what: str) -> Change:
    return Change(
        kind=ChangeKind.PUBLIC_MACRO_VALUE_CHANGED,
        symbol=name,
        description=what,
        old_value=before,
        new_value=after,
    )


@registry.detector(
    "public_macro_constants", requires_support=_comparable, support_is_trigger=True
)
def diff_public_macro_constants(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Integer macros of the old header, read from the two inventories alone."""
    if not _comparable(old, new)[0]:
        return []
    left, right = old.public_macro_constants or {}, new.public_macro_constants or {}
    changes = []
    for name, before in sorted(left.items()):
        # Only identifiers can name macros. Context keys never qualify.
        if not name.isidentifier() or not before.isdecimal():
            continue
        after = right.get(name)
        if after is None:
            changes.append(
                Change(
                    kind=ChangeKind.PUBLIC_MACRO_REMOVED,
                    symbol=name,
                    description=f"Public macro {name!r} was removed from the header.",
                    old_value=before,
                    new_value="",
                )
            )
        elif after.isdecimal() and before != after:
            what = f"Public macro {name!r} changed value from {before} to {after}."
            changes.append(_value_changed(name, before, after, what))
    return changes


@registry.detector(
    "public_macro_enumerators", requires_support=_comparable, support_is_trigger=True
)
def diff_public_macro_enumerators(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Names whose value comes from a macro on one side and an enumerator on
    the other. A macro replaces the enumerator of the same name in every later
    use, so a rebuilt client gets the macro's value though the enum is equal."""
    if not _comparable(old, new)[0]:
        return []
    left, right = old.public_macro_constants or {}, new.public_macro_constants or {}
    before_values, after_values = selector_values(old), selector_values(new)
    changes = []
    for name in sorted(before_values.keys() & right.keys()):
        hides = not left.get(name, "").isdecimal()
        if hides == (right[name] == SELF_VALUE):
            continue  # Two enumerators, or two macros: compared elsewhere.
        before, after = before_values[name], after_values[name]
        if not _is_integer(before) or not _is_integer(after) or before == after:
            continue
        what = (
            f"New public macro {name!r} replaces the enumerator "
            f"with value {before} by {after}."
            if hides
            else f"Public macro {name!r} changed value from {before} to {after}."
        )
        changes.append(_value_changed(name, before, after, what))
    return changes
