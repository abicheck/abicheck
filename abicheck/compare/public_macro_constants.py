# SPDX-License-Identifier: Apache-2.0
"""Compare successful single-header inventories under the same predefines."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..detector_registry import registry
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind

if TYPE_CHECKING:
    from ..model import AbiSnapshot


def _comparable(old: AbiSnapshot, new: AbiSnapshot) -> tuple[bool, str | None]:
    left, right = old.public_macro_constants, new.public_macro_constants
    if (
        not left
        or not right
        or any(
            not left.get(key) or left[key] != right.get(key)
            for key in ("@producer", "@header", "@environment")
        )
    ):
        return False, "requires comparable public macro inventories on both sides"
    return True, None


def _enumerators(snapshot: AbiSnapshot) -> dict[str, int]:
    """Enumeration constants that a client names without a scope."""
    return {
        member.name: member.value
        for enum in snapshot.declarations.enums
        if enum.is_scoped is not True and "::" not in (enum.qualified_name or "")
        for member in enum.members
    }


@registry.detector(
    "public_macro_constants", requires_support=_comparable, support_is_trigger=True
)
def diff_public_macro_constants(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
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
            kind = ChangeKind.PUBLIC_MACRO_REMOVED
            description = f"Public macro {name!r} was removed from the header."
        elif after.isdecimal() and before != after:
            kind = ChangeKind.PUBLIC_MACRO_VALUE_CHANGED
            description = (
                f"Public macro {name!r} changed value from {before} to {after}."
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
    # A macro replaces the enumerator of the same name in every later use, so
    # a rebuilt client gets the macro's value even if the enum is unchanged.
    for name, value in sorted(_enumerators(old).items()):
        after = right.get(name)
        if name in left or after is None or not after.isdecimal():
            continue
        if int(after) != value:
            changes.append(
                Change(
                    kind=ChangeKind.PUBLIC_MACRO_VALUE_CHANGED,
                    symbol=name,
                    description=(
                        f"New public macro {name!r} replaces the enumerator "
                        f"with value {value} by {after}."
                    ),
                    old_value=str(value),
                    new_value=after,
                )
            )
    return changes
