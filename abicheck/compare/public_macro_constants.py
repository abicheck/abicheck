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
    return changes
