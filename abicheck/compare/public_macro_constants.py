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


def _is_integer(value: str | None) -> bool:
    return value is not None and value.lstrip("-").isdecimal()


@registry.detector(
    "public_macro_constants", requires_support=_comparable, support_is_trigger=True
)
def diff_public_macro_constants(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    if not _comparable(old, new)[0]:
        return []
    left, right = old.public_macro_constants or {}, new.public_macro_constants or {}
    after_values = selector_values(new)
    changes = []
    for name, before in sorted(selector_values(old).items()):
        if not _is_integer(before) or (name not in left and name not in right):
            continue
        # A macro replaces the enumerator of the same name in every later use,
        # so a rebuilt client gets the macro's value though the enum is equal.
        hides = not left.get(name, "").isdecimal()
        if hides and right.get(name) in (None, SELF_VALUE):
            continue  # An enumerator on both sides: the enum comparison owns it.
        after = after_values[name] if name in right else None
        if after is None:
            kind = ChangeKind.PUBLIC_MACRO_REMOVED
            description = f"Public macro {name!r} was removed from the header."
        elif _is_integer(after) and before != after:
            kind = ChangeKind.PUBLIC_MACRO_VALUE_CHANGED
            description = (
                f"New public macro {name!r} replaces the enumerator "
                f"with value {before} by {after}."
                if hides
                else f"Public macro {name!r} changed value from {before} to {after}."
            )
        else:
            continue
        changes.append(
            Change(
                kind=kind,
                symbol=name,
                description=description,
                old_value=before,
                new_value=after or "",
            )
        )
    return changes
