# SPDX-License-Identifier: Apache-2.0
"""The public macros of two source-replay surfaces, compared by definition."""

from __future__ import annotations

from collections.abc import Collection
from typing import TYPE_CHECKING

from ..model.change import Change
from ..model.macro_definitions import MacroTable, encode
from .macro_definition_change import (
    macro_became_declaration,
    macro_definition_change,
    macro_removed,
    value_changed,
)

if TYPE_CHECKING:
    from ..buildsource.source_abi import SourceAbiSurface, SourceEntity

__all__ = ["changed_macros", "removed_macros"]


def _by_name(surface: SourceAbiSurface) -> dict[str, SourceEntity]:
    return {e.qualified_name: e for e in surface.reachable_macros}


def _table(surface: SourceAbiSurface) -> MacroTable:
    """The definitions whose form is recorded; older facts leave it out."""
    return MacroTable(
        {
            e.qualified_name: encode(
                e.value if form == "function-like" else f" {e.value}"
            )
            for e in surface.reachable_macros
            if (form := e.relations.get("macro_form"))
        }
    )


def changed_macros(
    old: SourceAbiSurface, new: SourceAbiSurface
) -> list[tuple[SourceEntity, Change]]:
    """The macros both surfaces define, and what their difference means."""
    left, right = _by_name(old), _by_name(new)
    before, after = _table(old), _table(new)
    found = []
    for name in sorted(left.keys() & right.keys()):
        old_value, new_value = left[name].value, right[name].value
        if before.get(name) is not None and after.get(name) is not None:
            # The language is not recorded; C reads a lone 'a' as an int.
            change = macro_definition_change(name, before, after, cxx=False)
        elif old_value != new_value:
            what = f"Public macro {name!r} changed: {old_value!r} -> {new_value!r}."
            change = value_changed(name, old_value, new_value, what)
        else:
            change = None
        if change is not None:
            found.append((right[name], change))
    return found


def removed_macros(
    old: SourceAbiSurface, new: SourceAbiSurface, declared: Collection[str]
) -> list[tuple[SourceEntity, Change]]:
    """The macros only *old* defines. *declared* are the other names of the new
    headers, next to those *new* holds itself."""
    left, right = _by_name(old), _by_name(new)
    names = {e.qualified_name for e in new.reachable_declarations}.union(declared)
    return [
        (
            left[name],
            (macro_became_declaration if name in names else macro_removed)(
                name, left[name].value
            ),
        )
        for name in sorted(left.keys() - right.keys())
    ]
