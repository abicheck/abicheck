# SPDX-License-Identifier: Apache-2.0
"""Position-indexed pack-index parameter evidence for stable C names."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from ..model.declarations import Function

__all__ = ["PackIndexTable", "capture_pack_index_types", "restore_pack_index_types"]

PackIndexTable = dict[str, list[str | None] | None]


def capture_pack_index_types(functions: Iterable[Function]) -> PackIndexTable:
    rows: PackIndexTable = {}
    for fn in functions:
        if fn.is_extern_c:
            values = [p.resolved_pack_index_type for p in fn.params]
            if any(values):
                rows[fn.mangled] = values
    return rows


def restore_pack_index_types(
    functions: Iterable[Function], rows: Mapping[str, list[str | None] | None]
) -> None:
    for fn in functions:
        values = rows.get(fn.mangled) if fn.is_extern_c else None
        if values is not None and len(values) == len(fn.params):
            for param, value in zip(fn.params, values, strict=True):
                param.resolved_pack_index_type = value
