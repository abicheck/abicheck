# SPDX-License-Identifier: Apache-2.0
"""Which macros differ because the two runs did, and not the headers.

Another compiler, target or ``-D`` option gives a macro another definition, or
takes another branch around it. An inventory records what each macro depends on
outside the headers, so such a macro is left out by itself and every other one
is compared.
"""

from __future__ import annotations

from collections.abc import Mapping

from ..model.comparison_memo import comparison_memoized, comparison_memoized_pair
from ..model.macro_definitions import MacroTable
from ..model.public_macro_values import (
    ENVIRONMENT_PREFIX,
    GUARD_VALUE,
    SELF_VALUE,
    client_macros,
    dependencies,
    environment_differs,
)

__all__ = ["differing_through_environment", "environment_names", "macro_table"]

_Inventory = Mapping[str, str]


def macro_table(inventory: _Inventory) -> MacroTable:
    """The table of *inventory*, one for all readers inside a comparison: it
    keeps every expansion it was asked for."""
    return comparison_memoized("macro_table", inventory, lambda: MacroTable(inventory))


def environment_names(left: _Inventory, right: _Inventory) -> frozenset[str]:
    """The macros whose difference, if any, an outside macro can explain."""
    return comparison_memoized_pair(
        "macro_environment_names",
        left,
        right,
        lambda: _environment_names(left, right),
    )


def _environment_names(left: _Inventory, right: _Inventory) -> frozenset[str]:
    before, after = macro_table(left), macro_table(right)
    return frozenset(
        name
        for name in client_macros(left).keys() | client_macros(right).keys()
        if environment_differs(name, left, right)
        or _names_one(name, left, right, before, after)
    )


def differing_through_environment(left: _Inventory, right: _Inventory) -> list[str]:
    """Those of the old headers that read differently now."""
    before, after = macro_table(left), macro_table(right)
    old, new = client_macros(left), client_macros(right)

    def differs(name: str) -> bool:
        if before.get(name) is None or after.get(name) is None:
            return old[name] != new.get(name)
        return before.meaning(name) != after.meaning(name) or _names_one(
            name, left, right, before, after
        )

    return sorted(
        name
        for name in environment_names(left, right) & old.keys()
        if old[name] not in (GUARD_VALUE, SELF_VALUE) and differs(name)
    )


def _names_one(
    name: str,
    left: _Inventory,
    right: _Inventory,
    before: MacroTable,
    after: MacroTable,
) -> bool:
    """Whether the text of *name* reads an outside macro on both sides that only
    one side defines, or that has two definitions. The expansion stops at such a
    name, because an inventory holds no definition for it."""
    outside = {
        word
        for word in dependencies(name, left) | dependencies(name, right)
        if left.get(ENVIRONMENT_PREFIX + word) != right.get(ENVIRONMENT_PREFIX + word)
    }
    if not outside or before.get(name) is None or after.get(name) is None:
        return False
    return bool(outside & _words(before, name) & _words(after, name))


def _words(table: MacroTable, name: str) -> set[str]:
    meaning = table.meaning(name)
    return {*meaning.tokens}.union(*(tokens for _, tokens in meaning.leaves))
