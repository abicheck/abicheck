# SPDX-License-Identifier: Apache-2.0
"""The public macros of two source-replay surfaces, compared by definition."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..model.change import Change
from ..model.macro_definitions import MacroTable, encode
from .macro_definition_change import (
    MacroComparison,
    Signatures,
    macro_became_declaration,
    macro_change,
    macro_removed,
    value_changed,
)

if TYPE_CHECKING:
    from ..buildsource.source_abi import SourceAbiSurface, SourceEntity

__all__ = ["Declared", "changed_macros", "removed_macros"]

#: What the header tier saw declared in the old and in the new headers.
Declared = tuple[Signatures, Signatures]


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
    old: SourceAbiSurface, new: SourceAbiSurface, declared: Declared
) -> list[tuple[SourceEntity, Change]]:
    """The macros both surfaces define, and what their difference means."""
    left, right = _by_name(old), _by_name(new)
    # The language is not recorded; C reads a lone 'a' as an int.
    macros = MacroComparison(
        _table(old),
        _table(new),
        cxx=False,
        old_calls=declared[0],
        new_calls=declared[1],
        library=new.library,
    )
    found = []
    for name in sorted(left.keys() & right.keys()):
        old_value, new_value = left[name].value, right[name].value
        if macros.before.get(name) and macros.after.get(name):
            change = macro_change(macros, name)
        elif old_value != new_value:
            what = f"Public macro {name!r} changed: {old_value!r} -> {new_value!r}."
            change = value_changed(name, old_value, new_value, what)
        else:
            change = None
        if change is not None:
            found.append((right[name], change))
    return found


def removed_macros(
    old: SourceAbiSurface, new: SourceAbiSurface, declared: Declared
) -> list[tuple[SourceEntity, Change]]:
    """The macros only *old* defines. *declared* are the other names of the new
    headers, next to those *new* holds itself."""
    left, right = _by_name(old), _by_name(new)
    names = {e.qualified_name for e in new.reachable_declarations}.union(declared[1])
    return [
        (
            left[name],
            (macro_became_declaration if name in names else macro_removed)(
                name, left[name].value
            ),
        )
        for name in sorted(left.keys() - right.keys())
    ]
