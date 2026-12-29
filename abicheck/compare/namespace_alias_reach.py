# SPDX-License-Identifier: Apache-2.0
"""Whether a header-only function kept its name through a namespace alias.

A library that renames ``inline namespace v1`` to ``v2`` and adds
``namespace v1 = v2;`` keeps every spelling of its functions: ``lib::f`` through
the inline namespace and ``lib::v1::f`` through the alias. A function that the
library never exported has no linker name to lose either, so nothing was removed.
"""

from __future__ import annotations

import functools
from collections.abc import Mapping
from typing import TYPE_CHECKING

from ..diff_cxx_rules import itanium_scope_components
from ..model.comparison_memo import comparison_memoized
from ..model.source_name_table import (
    INLINE_NAMESPACE,
    NAMESPACE_ALIAS,
    family_rows,
)
from ..model.surface_facts import is_export_confirmed_absent

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Function


def _encoded(components: tuple[str, ...]) -> str:
    """The Itanium source names of a namespace path."""
    return "".join(f"{len(part)}{part}" for part in components)


def _alias_rows(table: Mapping[str, str]) -> tuple[dict[str, str], dict[str, str]]:
    return family_rows(table, INLINE_NAMESPACE), family_rows(table, NAMESPACE_ALIAS)


def reached_through_alias(mangled: str, f_old: Function, new: AbiSnapshot) -> bool:
    """Whether *new* declares *f_old* in the namespace that its old namespace's
    name is now an alias of."""
    if new.cxx_source_names is None or not is_export_confirmed_absent(f_old):
        return False
    # Read once per comparison: a removed function asks, and the table grows
    # with the declarations.
    inline, aliases = comparison_memoized(
        "namespace_alias_rows",
        new,
        functools.partial(_alias_rows, new.cxx_source_names),
    )
    if not aliases:
        return False
    components = itanium_scope_components(mangled) or ()
    for depth in range(len(components) - 1, 0, -1):
        scope = tuple(components[:depth])
        target = aliases.get("::".join(scope))
        if target is None:
            continue
        if target not in inline:
            return False  # ``lib::f`` may have named it, and no longer does
        # One name for one name keeps the substitution numbers of the rest.
        moved = tuple(target.split("::"))
        renamed = mangled.replace(_encoded(scope), _encoded(moved))
        found = new.function_map.get(renamed) if len(moved) == depth else None
        return found is not None and (
            not found.is_deleted and found.return_type == f_old.return_type
        )
    return False
