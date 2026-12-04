# SPDX-License-Identifier: Apache-2.0
"""Pack-index evidence keyed by C parameter slots and function symbols."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from ..model.declarations import Function

__all__ = [
    "PackIndexTable",
    "capture_pack_index_returns",
    "capture_pack_index_types",
    "restore_pack_index_returns",
    "restore_pack_index_types",
]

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


def capture_pack_index_returns(functions: Iterable[Function]) -> dict[str, str]:
    if not isinstance(functions, Sequence):
        functions = tuple(functions)
    rows = {
        fn.mangled: value
        for fn in functions
        if (value := fn.resolved_pack_index_return) is not None and fn.mangled
    }
    if not rows:
        return rows
    # A duplicate that lacks the fact also makes the symbol-level join ambiguous.
    for fn in functions:
        found = rows.get(fn.mangled)
        if found is not None and found != fn.resolved_pack_index_return:
            del rows[fn.mangled]
    return rows


def restore_pack_index_returns(
    functions: Iterable[Function], rows: Mapping[str, str]
) -> None:
    for fn in functions:
        if fn.mangled and fn.mangled in rows:
            fn.resolved_pack_index_return = rows[fn.mangled]
