# SPDX-License-Identifier: Apache-2.0
"""Pair a header-only declaration whose linkage changed between two versions.

``static inline int f(int)`` and ``inline int f(int)`` are one source entity:
every consumer compiles its own copy and calls it the same way. Internal
linkage is part of the symbol (``_ZL1fi`` / ``_Z1fi``), and one header backend
gives a ``static`` function no mangled name at all, so the symbol join reads
the edit as a removal plus an addition. The two declarations are joined here,
once, before any per-pair detector runs, and then compared like any other pair.

A pair needs the same scoped source name (and, for a function, the same
parameter types), and one of two edits, on confirmed export evidence:

* between internal and external linkage, with no export on either side;
* internal linkage to an exported definition: a built client keeps its own
  copy, a rebuilt one calls the new export.

The opposite of the second edit withdraws a symbol, so it stays a removal. A
name that identifies two candidates joins none.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Hashable, Mapping
from typing import TypeVar

from ..model.declarations import Function, Variable
from ..model.header_only_definition import (
    is_header_only_function,
    is_header_only_variable,
    is_internal_free_function,
    is_internal_variable,
    qualified_source_name,
)
from ..model.snapshot import AbiSnapshot
from ..model.surface_facts import is_binary_exported

__all__ = ["join_function_linkage_flips", "join_variable_linkage_flips"]

_Decl = TypeVar("_Decl", Function, Variable)


def _function_identity(fn: Function) -> Hashable:
    return (
        qualified_source_name(fn),
        tuple(param.type for param in fn.params),
        fn.is_variadic,
    )


def _joined(
    old_map: Mapping[str, _Decl],
    new_map: Mapping[str, _Decl],
    header_only_old: Callable[[_Decl], bool],
    header_only_new: Callable[[_Decl], bool],
    internal: Callable[[_Decl], bool],
    identity: Callable[[_Decl], Hashable],
) -> dict[str, str]:
    """New key to old key, for each unambiguous linkage flip."""
    removed = [k for k, d in old_map.items() if k not in new_map and header_only_old(d)]
    if not removed:
        return {}
    added = [k for k in new_map if k not in old_map]
    if not added:
        return {}
    candidates: dict[Hashable, tuple[list[str], list[str]]] = defaultdict(
        lambda: ([], [])
    )
    for key in removed:
        candidates[identity(old_map[key])][0].append(key)
    for key in added:
        candidates[identity(new_map[key])][1].append(key)

    def flipped(before: _Decl, after: _Decl) -> bool:
        if header_only_new(after):
            return internal(before) or internal(after)
        return internal(before) and is_binary_exported(after)

    return {
        after[0]: before[0]
        for before, after in candidates.values()
        if len(before) == len(after) == 1
        and flipped(old_map[before[0]], new_map[after[0]])
    }


def _shared_keys(
    old_map: dict[str, _Decl], new_map: dict[str, _Decl], flips: dict[str, str]
) -> tuple[dict[str, _Decl], dict[str, _Decl]]:
    """Both maps with each flip under one key: the exported symbol when the new
    declaration has one, since the finding is about it, else the old symbol."""
    if not flips:
        return old_map, new_map
    exported = {
        before: after
        for after, before in flips.items()
        if is_binary_exported(new_map[after])
    }
    return (
        {exported.get(key, key): decl for key, decl in old_map.items()},
        {
            key if flips.get(key) in exported else flips.get(key, key): decl
            for key, decl in new_map.items()
        },
    )


def join_function_linkage_flips(
    old_map: dict[str, Function], new_map: dict[str, Function]
) -> tuple[dict[str, Function], dict[str, Function]]:
    """Both surfaces, with the two declarations of a flip under one key."""
    flips = _joined(
        old_map,
        new_map,
        is_header_only_function,
        is_header_only_function,
        is_internal_free_function,
        _function_identity,
    )
    return _shared_keys(old_map, new_map, flips)


def join_variable_linkage_flips(
    old_map: dict[str, Variable],
    new_map: dict[str, Variable],
    old: AbiSnapshot,
    new: AbiSnapshot,
) -> tuple[dict[str, Variable], dict[str, Variable]]:
    """:func:`join_function_linkage_flips` for objects."""
    flips = _joined(
        old_map,
        new_map,
        lambda var: is_header_only_variable(var, old),
        lambda var: is_header_only_variable(var, new),
        is_internal_variable,
        qualified_source_name,
    )
    return _shared_keys(old_map, new_map, flips)
