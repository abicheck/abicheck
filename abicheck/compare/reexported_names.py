# SPDX-License-Identifier: Apache-2.0
"""Declarations that moved to another scope and kept their old name.

``namespace old_ns { using new_ns::S; }`` (or an alias declaration of the same
name) leaves every use of ``old_ns::S`` compiling, now naming ``new_ns::S``.
The class is then compared with its new self instead of read as removed. Only
what a caller compiles itself is kept this way: an exported member's symbol
spells the new scope, and an existing caller still misses the old one.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from typing import TYPE_CHECKING

from ..model import source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.surface_facts import is_binary_exported

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Function
    from ..model.change import Change

__all__ = [
    "drop_moved_inline_removals",
    "reexported_names",
    "removed_names",
]


def reexported_names(snap: AbiSnapshot) -> dict[str, str]:
    """``{name: the type it names}`` for each class or enumeration *snap*
    offers under a name of another scope."""
    declared = {
        *(t.qualified_name or t.name for t in snap.declarations.types),
        *(e.qualified_name or e.name for e in snap.declarations.enums),
    }
    leaves: dict[str, list[str]] = {}
    for name in declared:
        leaves.setdefault(name.rpartition("::")[2], []).append(name)
    named = {}
    for alias, target in snap.declarations.typedefs_qualified.items():
        # CastXML spells the target without its scope.
        found = [target] if target in declared else leaves.get(target, [])
        if len(found) == 1 and found[0] != alias:
            named[alias] = found[0]
    for name, value in keys.family_rows(
        snap.cxx_source_names or {}, keys.USING
    ).items():
        targets = {
            f"{owner}::{leaf}" if owner else leaf
            for kind, owner, leaf, *_ in keys.decode_members(value)
            if kind == "type"
        }
        if len(targets) == 1 and (target := targets.pop()) in declared:
            named[name] = target
    return {alias: target for alias, target in named.items() if alias not in declared}


def _reexported_functions(snap: AbiSnapshot) -> dict[str, str]:
    """``{name: the function it names}`` for namespace using-declarations."""
    named = {}
    for name, value in keys.family_rows(
        snap.cxx_source_names or {}, keys.USING
    ).items():
        owners = {
            f"{owner}::{leaf}" if owner else leaf
            for kind, owner, leaf, *_ in keys.decode_members(value)
            if kind == "function"
        }
        if len(owners) == 1:
            named[name] = owners.pop()
    return named


def _moved(
    removed: Collection[str],
    old_functions: Mapping[str, Function],
    new: AbiSnapshot,
) -> set[str]:
    """The *removed* functions no library exported that the new headers still
    declare, once every re-exported name is read as what it names."""
    names = {**_reexported_functions(new), **reexported_names(new)}
    candidates = [
        symbol
        for symbol in removed
        if (function := old_functions.get(symbol)) is not None
        and not is_binary_exported(function)
    ]
    if not names or not candidates:
        return set()
    from ..demangle import demangle_batch

    added = [
        symbol
        for function in new.declarations.functions
        if (symbol := function.mangled) not in old_functions
    ]
    spelled = demangle_batch([s for s in (*candidates, *added) if s.startswith("_Z")])
    pattern = re.compile(
        "|".join(rf"{re.escape(n)}\b" for n in sorted(names, key=len, reverse=True))
    )
    declared = {spelled.get(symbol, symbol) for symbol in added}
    return {
        symbol
        for symbol in candidates
        if pattern.sub(lambda m: names[m[0]], spelled.get(symbol, symbol)) in declared
    }


def drop_moved_inline_removals(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """*changes* without the removal of an inline function that only moved."""
    inline = {
        change.symbol
        for change in changes
        if change.kind is ChangeKind.INLINE_FUNCTION_REMOVED
    }
    moved = _moved(inline, old.function_map, new) if inline else set()
    return [
        change
        for change in changes
        if change.kind is not ChangeKind.INLINE_FUNCTION_REMOVED
        or change.symbol not in moved
    ]


def removed_names(
    old_map: Mapping[str, Function], new_map: Mapping[str, Function], new: AbiSnapshot
) -> set[str]:
    """The keys of *old_map* no function of *new_map* stands for."""
    removed = set(old_map) - set(new_map)
    return removed - _moved(removed, old_map, new) if removed else removed
