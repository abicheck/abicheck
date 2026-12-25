# SPDX-License-Identifier: Apache-2.0
"""The names of a header that a client writes, and what a macro does to them.

The preprocessor knows no scope. A macro ``size`` replaces the member in
``s.size``, the namespace in ``size::f()`` and the enumerator in ``E::size``.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ..model.change import Change
from ..model.macro_constants import evaluate
from ..model.macro_definitions import MacroTable
from ..model.surface_facts import is_header_declared
from ..model.vocabulary import AccessLevel
from .macro_definition_change import expansion_changed, value_changed
from .type_symbol_disambiguation import function_scope

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Function, Variable

__all__ = [
    "ClientNames",
    "client_names",
    "declared_names",
    "enumerators",
    "member_names",
    "replaced_declaration",
    "tag_names",
]

#: Arguments a call of a variadic function may pass, as far as any client goes.
_MANY = 64


@dataclass(frozen=True)
class ClientNames:
    """The names one header declares, by the way a client writes them."""

    #: Unqualified functions, objects and types; a function with the numbers of
    #: arguments a call may pass, anything else with none.
    calls: dict[str, Collection[int]] = field(default_factory=dict)
    #: Unscoped enumerators and named constants, with their values.
    constants: dict[str, str] = field(default_factory=dict)
    enumerators: frozenset[str] = frozenset()
    #: Names of types, which stand in a declaration.
    types: frozenset[str] = frozenset()


def enumerators(snapshot: AbiSnapshot) -> dict[str, str]:
    """The enumerators a client writes with no qualification, and their values."""
    return {
        member.name: str(member.value)
        for enum in snapshot.declarations.enums
        if enum.is_scoped is not True and "::" not in (enum.qualified_name or "")
        for member in enum.members
    }


def _counts(f: Function) -> range:
    required = sum(p.default is None for p in f.params)
    return range(required, (_MANY if f.is_variadic else len(f.params)) + 1)


def _parts(name: str) -> list[str]:
    """The identifiers of a qualified name, without template arguments."""
    plain, depth = [], 0
    for char in name.partition("(")[0]:
        depth += (char == "<") - (char == ">")
        if depth == 0 and char != ">":
            plain.append(char)
    return [p for p in "".join(plain).split("::") if p.isidentifier()]


def member_names(snapshot: AbiSnapshot) -> frozenset[str]:
    """The names a client writes behind ``.``, ``->`` or ``::``, before ``::``,
    and in C behind ``struct``."""
    names = set(_member_names(snapshot))
    if snapshot.language_profile == "c":
        names |= tag_names(snapshot)
    return frozenset(names)


def tag_names(snapshot: AbiSnapshot) -> set[str]:
    """The names of records and enumerations declared in no scope."""
    names = {t.name for t in snapshot.declarations.types} | {
        e.name for e in snapshot.declarations.enums
    }
    return {name for name in names if name.isidentifier()}


def _member_names(snapshot: AbiSnapshot) -> Iterator[str]:
    symbols: list[Function | Variable] = [
        *snapshot.declarations.functions,
        *snapshot.declarations.variables,
    ]
    for symbol in symbols:
        if is_header_declared(symbol):
            # A backend writes the name alone; the scope is in the linkage name.
            if scope := function_scope(symbol.name, symbol.mangled):
                yield from (part for s in scope for part in _parts(s))
                yield from _parts(symbol.name)[-1:]
    for name in (
        *(t.qualified_name or t.name for t in snapshot.declarations.types),
        *(e.qualified_name or e.name for e in snapshot.declarations.enums),
        *snapshot.declarations.typedefs,
    ):
        parts = _parts(name)
        if "::" in name:
            yield from parts
    for record in snapshot.declarations.types:
        for member in record.fields:
            if member.access is not AccessLevel.PRIVATE and member.name:
                yield member.name
    for enum in snapshot.declarations.enums:
        # `E::RED` is written for a named enumeration only.
        if enum.is_scoped is True or enum.name.isidentifier():
            yield from (member.name for member in enum.members)


def client_names(snapshot: AbiSnapshot) -> ClientNames:
    """Every unqualified name the headers of *snapshot* declare for a client."""
    calls: dict[str, set[int]] = {}
    for v in snapshot.declarations.variables:
        if is_header_declared(v):
            calls.setdefault(v.name, set())
    # In C a tag is written behind `struct` or `enum`, so it is no plain name.
    tagged = snapshot.language_profile == "c"
    types = set(snapshot.declarations.typedefs)
    if not tagged:
        types |= tag_names(snapshot)
    for name in types:
        calls.setdefault(name, set())
    for f in snapshot.declarations.functions:
        if is_header_declared(f):
            calls.setdefault(f.name, set()).update(_counts(f))
    names = enumerators(snapshot)
    return ClientNames(
        calls={n: c for n, c in calls.items() if n.isidentifier()},
        constants={**snapshot.declarations.constants, **names},
        enumerators=frozenset(names),
        types=frozenset(types),
    )


def declared_names(snapshot: AbiSnapshot | None) -> dict[str, Collection[int]]:
    """Every unqualified name, for a reader that has the macros only."""
    if snapshot is None:
        return {}
    names = client_names(snapshot)
    return {**dict.fromkeys(names.constants, ()), **names.calls}


def replaced_declaration(
    name: str,
    table: MacroTable,
    declared: ClientNames,
    members: Collection[str],
    cxx: bool,
) -> Change | None:
    """The finding for a new macro over a name the old header declares."""
    member = name in members
    if not (member or name in declared.calls or name in declared.constants):
        return None
    d = table.get(name)
    assert d is not None
    shown = d.spelling()
    tokens = table.expansion(name)
    if d.params is None and not table.meaning(name).leaves:
        # `s.size` became `s.5`, `T x` became `5 x` and `f(1)` became `5(1)`.
        no_name = not tokens or evaluate(tokens, cxx=cxx) is not None
        plain = name in declared.calls or name in declared.constants
        called = bool(declared.calls.get(name)) and bool(tokens)
        if no_name and (called or name in declared.types or (member and not plain)):
            what = (
                f"New public macro {name!r} replaces the declaration of that name by "
                f"{shown or 'nothing'!r}. A use of the declaration does not compile."
            )
            return value_changed(name, "", shown, what)
    what = (
        f"New public macro {name!r} replaces the declaration of that name. "
        "Rebuilt code gets the macro; built code keeps the declaration."
    )
    return expansion_changed(name, "", shown, what)
