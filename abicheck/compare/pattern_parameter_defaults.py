# SPDX-License-Identifier: Apache-2.0
"""Default arguments of the members of a class template instantiation.

Clang instantiates a default argument only where a call uses it, so its record
of ``Box<int>::get(int, int)`` does not say that the pattern declares
``get(int, int = 1)``. A call can leave the argument out all the same
([temp.inst]/14). This module copies the pattern's defaults to the member.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from ..model.declarations import Function
from ..model.export_entity_name import strip_template_args
from ..model.fact import replace_with_fact_sync
from ..model.identity import Namespace, Record
from ..model.snapshot import AbiSnapshot

#: The qualified name without template arguments, and the parameter count.
_Key = tuple[str, int]


def _pattern_key(function: Function) -> _Key | None:
    entity = function.entity_id
    if entity is None or not any(isinstance(part, Record) for part in entity.scope):
        return None
    scope = [
        part.name
        for part in entity.scope
        if isinstance(part, (Namespace, Record)) and part.name
    ]
    name = "::".join([*scope, entity.leaf_name])
    return strip_template_args(name), len(function.params)


def with_pattern_defaults(
    functions: Mapping[str, Function], snapshot: AbiSnapshot
) -> Mapping[str, Function]:
    """*functions* with each default that only the member's pattern records."""
    if snapshot.ast_producer != "clang":
        return functions
    patterns: dict[_Key, list[Function]] = {}
    for function in snapshot.declarations.functions:
        if any(p.default is not None for p in function.params):
            if not function.mangled.startswith("_Z") and (
                key := _pattern_key(function)
            ):
                patterns.setdefault(key, []).append(function)
    if not patterns:
        return functions
    completed = dict(functions)
    for symbol, function in functions.items():
        if not symbol.startswith("_Z") or "I" not in symbol:
            continue
        member = strip_template_args(function.name), len(function.params)
        found = patterns.get(member, [])
        types = [p.type for p in function.params]
        if len(found) > 1:
            found = [f for f in found if [p.type for p in f.params] == types]
        if len(found) != 1 or any(p.default is not None for p in function.params):
            continue
        params = [
            p if q.default is None else replace(p, default=q.default)
            for p, q in zip(function.params, found[0].params, strict=True)
        ]
        completed[symbol] = replace_with_fact_sync(function, params=params)
    return completed
