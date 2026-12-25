# SPDX-License-Identifier: Apache-2.0
"""Whether a header-only function kept its name through a namespace alias.

A library that renames ``inline namespace v1`` to ``v2`` and adds
``namespace v1 = v2;`` keeps every spelling of its functions: ``lib::f`` through
the inline namespace and ``lib::v1::f`` through the alias. A function that the
library never exported has no linker name to lose either, so nothing was removed.

A function with C linkage has a symbol that names no namespace. Moving it to
another one keeps every built consumer and can only break the source.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING

from ..diff_cxx_rules import itanium_scope_components
from ..diff_helpers import make_change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.source_contract_evidence import public_reachability
from ..model.source_name_table import (
    C_FUNCTION,
    INLINE_NAMESPACE,
    NAMESPACE_ALIAS,
    family_rows,
)
from ..model.surface_facts import is_export_confirmed_absent

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Function
    from ..model.change import Change


def _encoded(components: tuple[str, ...]) -> str:
    """The Itanium source names of a namespace path."""
    return "".join(f"{len(part)}{part}" for part in components)


def reached_through_alias(mangled: str, f_old: Function, new: AbiSnapshot) -> bool:
    """Whether *new* declares *f_old* in the namespace that its old namespace's
    name is now an alias of."""
    if new.cxx_source_names is None or not is_export_confirmed_absent(f_old):
        return False
    inline = family_rows(new.cxx_source_names, INLINE_NAMESPACE)
    aliases = family_rows(new.cxx_source_names, NAMESPACE_ALIAS)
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


def _aliased(name: str, table: Mapping[str, str]) -> str | None:
    """*name* with its namespace replaced by the inline one its alias names."""
    inline = family_rows(table, INLINE_NAMESPACE)
    for alias, target in family_rows(table, NAMESPACE_ALIAS).items():
        scope, parts = alias.split("::"), name.split("::")
        if parts[: len(scope)] == scope and target in inline:
            return "::".join((target, *parts[len(scope) :]))
    return None


def moved_c_functions(old: AbiSnapshot, new: AbiSnapshot) -> Iterator[Change]:
    """Functions with C linkage that both sides declare, in another namespace."""
    before = family_rows(old.cxx_source_names or {}, C_FUNCTION)
    table = new.cxx_source_names or {}
    after = family_rows(table, C_FUNCTION)
    for name in sorted(before.keys() - after.keys()):
        leaf = name.rpartition("::")[2]
        homes = sorted(n for n in after if n.rpartition("::")[2] == leaf)
        if not homes or leaf not in new.function_map:
            continue  # the function itself is gone, or this side did not say where
        kept = _aliased(name, table) in after
        yield make_change(
            ChangeKind.INLINE_NAMESPACE_VERSION_BUMPED,
            symbol=leaf,
            name=leaf,
            qualified_name=name,
            description=f"C function {name} is now declared as {homes[0]}; its "
            "symbol did not change"
            + (", and a namespace alias keeps the old name" if kept else ""),
            old_value=name,
            new_value=homes[0],
            effective_verdict=Verdict.COMPATIBLE if kept else Verdict.API_BREAK,
            modulation_rule="inline_namespace_version_bumped.c_linkage",
            modulation_reason="The symbol of a function with C linkage does not "
            "encode its namespace.",
            **public_reachability(True),
        )
