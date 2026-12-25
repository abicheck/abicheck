# SPDX-License-Identifier: Apache-2.0
"""The names a scope offers through a using-directive or a namespace alias.

``namespace a { using namespace b; }`` and ``namespace a = b;`` both let a caller
write ``a::S`` for ``b::S``. The directive answers only where ``a`` and its inline
namespaces declare no ``S``, and only when every namespace it leads to means the
same one ([namespace.qual]); ``scope_lookup`` does that lookup.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from ..model import source_name_table as keys
from ..model.comparison_memo import comparison_memoized
from .scope_lookup import ScopeLookup, join_scope

if TYPE_CHECKING:
    from ..model import AbiSnapshot

__all__ = ["NominatedNames", "nominated_names"]

_TYPES = frozenset({"class", "enumeration"})


class NominatedNames(NamedTuple):
    """``{name a caller writes: declaration it names}``."""

    types: dict[str, str]
    functions: dict[str, str]
    enumerators: dict[str, str]


def nominated_names(snap: AbiSnapshot) -> NominatedNames:
    """What *snap* offers this way, looked up once per comparison."""
    return comparison_memoized("nominated_names", snap, lambda: _nominated(snap))


def _nominated(snap: AbiSnapshot) -> NominatedNames:
    found = NominatedNames({}, {}, {})
    table = snap.cxx_source_names or {}
    aliases = keys.family_rows(table, keys.NAMESPACE_ALIAS)
    directives = keys.family_rows(table, keys.USING_DIRECTIVE)
    if not aliases and not directives:
        return found
    lookup = ScopeLookup(snap)
    #: What the caller writes -> the namespace whose names it then finds.
    scopes = {scope: scope for scope in lookup.directives} | {
        alias: _followed(target, aliases) for alias, target in aliases.items()
    }
    for written, scope in scopes.items():
        reached, todo = {scope}, [scope]
        while todo:
            space = todo.pop()
            nested = {n for n in lookup.inline if n.rpartition("::")[0] == space}
            nested |= lookup.directives.get(space, set())
            todo += nested - reached
            reached |= nested
        for leaf in {leaf for space in reached for leaf in lookup.names.get(space, ())}:
            entities = lookup.find(scope, leaf)
            names = {entity.name for entity in entities}
            kinds = {entity.kind for entity in entities}
            if len(names) != 1 or (name := names.pop()) == join_scope(written, leaf):
                continue
            if kinds <= _TYPES:
                found.types[join_scope(written, leaf)] = name
            elif kinds == {"function"}:
                found.functions[join_scope(written, leaf)] = name
            elif kinds == {"enumerator"}:
                found.enumerators[join_scope(written, leaf)] = name
    return found


def _followed(namespace: str, aliases: dict[str, str]) -> str:
    seen: set[str] = set()
    while namespace in aliases and namespace not in seen:
        seen.add(namespace)
        namespace = aliases[namespace]
    return namespace
