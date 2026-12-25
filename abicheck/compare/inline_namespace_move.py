# SPDX-License-Identifier: Apache-2.0
"""Exports whose names differ only by an inline namespace.

An inline namespace is part of the mangled name and not of the name a caller
writes, so moving a function into, out of or between them keeps every source
compiling and takes the symbol away. The headers say which namespaces are
inline, and then one symbol is enough. Without them a ``v1``/``__2`` segment
only suggests it, so two symbols have to agree.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..model.change_catalog.kinds import ChangeKind
from ..model.source_name_table import (
    INLINE_NAMESPACE,
    family_rows,
    without_inline_namespaces,
)
from .exported_by_mangled import exported_functions_by_mangled
from .naming_conventions import INLINE_NAMESPACE_MOVE, _strip_inline_ns

if TYPE_CHECKING:
    from ..model import AbiSnapshot
    from ..model.change import Change

__all__ = ["inline_namespace_moves"]


def inline_namespace_moves(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    old_map = exported_functions_by_mangled(old)
    new_map = exported_functions_by_mangled(new)
    removed = sorted(set(old_map) - set(new_map))
    added = sorted(set(new_map) - set(old_map))
    if not removed or not added:
        return []

    from ..demangle import demangle_batch

    spelled = demangle_batch([m for m in (*removed, *added) if m.startswith("_Z")])

    def name_of(mangled: str, declared: str) -> str:
        return declared if "::" in declared else spelled.get(mangled, declared)

    old_inline = family_rows(old.cxx_source_names or {}, INLINE_NAMESPACE)
    new_inline = family_rows(new.cxx_source_names or {}, INLINE_NAMESPACE)
    old_written = without_inline_namespaces(old_inline)
    new_written = without_inline_namespaces(new_inline)
    # Every removed symbol, versioned or not: a function can also move into
    # its first inline namespace.
    by_pattern: dict[str, str] = {}
    by_header: dict[str, str] = {}
    for mangled in removed:
        name = name_of(mangled, old_map[mangled].name)
        by_pattern.setdefault(_strip_inline_ns(name), mangled)
        full = spelled.get(mangled, name)
        by_header.setdefault(old_written(full), mangled)
    suggested, proven = 0, 0
    for mangled in added:
        name = name_of(mangled, new_map[mangled].name)
        full = spelled.get(mangled, name)
        if (old_inline or new_inline) and new_written(full) in by_header:
            proven += 1
        old_mangled = by_pattern.get(_strip_inline_ns(name))
        if old_mangled is not None and INLINE_NAMESPACE_MOVE.confirmed(
            (name_of(old_mangled, old_map[old_mangled].name), name),
            (old_mangled, mangled, old_map, new_map),
        ):
            suggested += 1
    count = max(suggested if suggested >= 2 else 0, proven)
    if not count:
        return []
    return [
        make_change(
            ChangeKind.INLINE_NAMESPACE_MOVED,
            symbol="__inline_namespace_move",
            detail=str(count),
            old_value=f"{count} symbols in old namespace",
            new_value=f"{count} symbols in new namespace",
        )
    ]
