# SPDX-License-Identifier: Apache-2.0
"""Declarations that moved to another scope and kept their old name.

``namespace old_ns { using new_ns::S; }`` (or an alias declaration of the same
name, a using-directive, or ``namespace old_ns = new_ns;``) leaves every use of ``old_ns::S`` compiling, now naming ``new_ns::S``.
The class is then compared with its new self instead of read as removed. Only
what a caller compiles itself is kept this way: an exported member's symbol
spells the new scope, and an existing caller still misses the old one.

A removal is dropped only where the two declarations are proved alike
(``declaration_equality``). A function that came back deleted, without a
default argument or with another result did not keep its callers.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..model import source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.surface_facts import is_binary_exported
from .declaration_equality import (
    renamer,
    same_class_rows,
    same_function,
    same_record,
)
from .declared_scopes import function_name
from .nominated_names import nominated_names
from .scope_lookup import join_scope

if TYPE_CHECKING:
    from ..model import AbiSnapshot, EnumType, Function, RecordType
    from ..model.change import Change

__all__ = [
    "drop_moved_inline_removals",
    "enumerators_offered",
    "moved_unchanged",
    "reexported_names",
    "removed_names",
    "type_removed",
]


def _members_by_scope(
    names: Collection[str], scopes: frozenset[str]
) -> dict[str, list[str]]:
    """For each of *scopes*, what follows ``scope::`` in every name below it."""
    found: dict[str, list[str]] = {}
    for name in names:
        at = name.find("::")
        while at != -1:
            if (scope := name[:at]) in scopes and (member := name[at + 2 :]):
                found.setdefault(scope, []).append(member)
            at = name.find("::", at + 1)
    return found


def reexported_names(snap: AbiSnapshot) -> dict[str, str]:
    """``{name: the type it names}`` for each class or enumeration *snap*
    offers under a name of another scope, the member types of one included."""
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
    for name, target in nominated_names(snap).types.items():
        if target in declared:
            named.setdefault(name, target)
    if named:
        members = _members_by_scope(declared, frozenset(named.values()))
        named |= {
            f"{alias}::{member}": f"{target}::{member}"
            for alias, target in named.items()
            for member in members.get(target, ())
        }
    # A class template is its pattern, which ``retained_names`` compares.
    patterns = keys.family_rows(snap.cxx_source_names or {}, keys.TEMPLATE_CLASS)
    return {
        alias: target
        for alias, target in named.items()
        if alias not in declared and target not in patterns
    }


def type_removed(type_: RecordType | EnumType, what: str = "Type") -> Change:
    return make_change(
        ChangeKind.TYPE_REMOVED,
        symbol=type_.name,
        description=f"{what} removed: {type_.name}",
        entity_id=type_.entity_id,
    )


def moved_unchanged(
    old: AbiSnapshot,
    new: AbiSnapshot,
    before: RecordType,
    after: RecordType,
    names: Mapping[str, str],
) -> bool:
    """Whether a moved class kept what no detector compares under its new
    name: who may name its members, and which operations it offers."""
    spell_old, spell_new = renamer(names), renamer({})
    return same_record(
        before, after, spell_old, spell_new, measured=True
    ) and same_class_rows(
        old,
        new,
        before.qualified_name or before.name,
        after.qualified_name or after.name,
        spell_old,
        spell_new,
    )


def enumerators_offered(
    new: AbiSnapshot, before: EnumType, after: EnumType, names: Mapping[str, str]
) -> bool:
    """Whether the scope a moved enumeration left still offers the enumerators
    it put there: a using-declaration of the type brings none of them."""
    if before.is_scoped or (after.is_scoped and before.is_scoped is None):
        return True
    scope = (before.qualified_name or before.name).rpartition("::")[0]
    if scope in names:
        return True  # it moved with the class that holds it
    offered = (new.enum_using_bindings or {}).get(scope) or {}
    target = after.qualified_name or after.name
    nominated = nominated_names(new).enumerators
    home = target.rpartition("::")[0]
    return all(
        offered.get(member.name, "").endswith(f"{target}::{member.name}")
        or nominated.get(join_scope(scope, member.name))
        == join_scope(home, member.name)
        for member in before.members
    )


def _reexported_functions(snap: AbiSnapshot) -> dict[str, str]:
    """``{name: the function it names}`` for the using-declarations and
    using-directives of namespaces, and their aliases."""
    named = dict(nominated_names(snap).functions)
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


def _moved(removed: Collection[str], old: AbiSnapshot, new: AbiSnapshot) -> set[str]:
    """The *removed* functions no library exported that the new headers still
    declare alike, once every re-exported name is read as what it names."""
    names = {**_reexported_functions(new), **reexported_names(new)}
    inline = keys.family_rows(new.cxx_source_names or {}, keys.INLINE_NAMESPACE)
    candidates = {
        symbol: function
        for symbol in removed
        if (function := old.function_map.get(symbol)) is not None
        and not is_binary_exported(function)
    }
    if not (names or inline) or not candidates:
        return set()
    from ..demangle import demangle_batch

    spelled = demangle_batch(
        [s for s in (*candidates, *new.function_map) if s.startswith("_Z")]
    )
    # A name written before an inline namespace took its declaration in is
    # still the one a caller writes.
    spell_new = keys.without_inline_namespaces(inline)
    spell_old = renamer({name: spell_new(target) for name, target in names.items()})
    tables = old.cxx_source_names, new.cxx_source_names

    def written(symbol: str) -> str:
        # A key abicheck made for a constructor spells its class after a marker.
        return spelled.get(symbol, symbol).replace("__abicheck_ctor__", "::")

    # Beside a deleted overload, a call may no longer reach the function; the
    # removal stays for ``retained_names`` to judge.
    refused = {
        value.partition("\n")[0]
        for value in keys.family_rows(tables[1] or {}, keys.DELETED).values()
    }
    declared: dict[str, list[Function]] = {}
    for symbol, function in new.function_map.items():
        declared.setdefault(spell_new(written(symbol)), []).append(function)
    return {
        symbol
        for symbol, function in candidates.items()
        if len(found := declared.get(spell_old(written(symbol)), [])) == 1
        and same_function(function, found[0], tables, spell_old, spell_new)
        and function_name(found[0]) not in refused
        # A call without a scope found it beside the type of an argument. What
        # that scope offers instead is for ``retained_names`` to say.
        and not (
            _beside_an_argument(spell_new(written(symbol)))
            and not _beside_an_argument(spell_new(written(found[0].mangled)))
        )
    }


def _beside_an_argument(written: str) -> bool:
    """Whether the function *written* takes a type of its own scope."""
    head, _, parameters = written.partition("(")
    scope = head.rpartition("::")[0]
    return bool(scope) and bool(
        re.search(rf"(?<![\w:]){re.escape(scope)}::", parameters)
    )


def drop_moved_inline_removals(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """*changes* without the removal of an inline function that only moved."""
    inline = {
        change.symbol
        for change in changes
        if change.kind is ChangeKind.INLINE_FUNCTION_REMOVED
    }
    moved = _moved(inline, old, new) if inline else set()
    return [
        change
        for change in changes
        if change.kind is not ChangeKind.INLINE_FUNCTION_REMOVED
        or change.symbol not in moved
    ]


def removed_names(
    old_map: Mapping[str, Function],
    new_map: Mapping[str, Function],
    old: AbiSnapshot,
    new: AbiSnapshot,
) -> set[str]:
    """The keys of *old_map* no function of *new_map* stands for."""
    removed = set(old_map) - set(new_map)
    return removed - _moved(removed, old, new) if removed else removed
