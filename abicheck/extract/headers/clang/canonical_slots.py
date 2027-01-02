# SPDX-License-Identifier: Apache-2.0
"""The ``canonical-type`` rows of ``model/source_name_table``.

One row per slot whose type no Itanium name encodes: a result, a variable, a
field, the bases and constructors of a class, and an alias. A slot written with
keywords alone has no row, because its text already says what it is.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable
from typing import Any, NamedTuple

from ....model.canonical_type_spelling import (
    adjusted_parameter,
    builtin_canonical_spelling,
)
from ....model.source_name_table import CANONICAL_TYPE
from .ast_inner import ast_inner
from .canonical_scopes import Scope
from .canonical_types import CanonicalTypes, has_flag
from .context import undecorated_symbol
from .return_type import return_type

__all__ = ["SLOT_KINDS", "Slot", "canonical_type_rows"]

_FUNCTIONS = frozenset({"FunctionDecl", "CXXMethodDecl", "CXXConversionDecl"})
_ALIASES = frozenset({"TypedefDecl", "TypeAliasDecl"})
SLOT_KINDS = (
    _FUNCTIONS
    | _ALIASES
    | {"CXXConstructorDecl", "CXXRecordDecl", "FieldDecl", "VarDecl"}
)
#: What a caller can see of a constructor besides its parameters.
_FLAGS = (
    "constexpr",
    "explicit",
    "explicitlyDefaulted",
    "explicitlyDeleted",
    "inline",
    "variadic",
)


class Slot(NamedTuple):
    node: dict[str, Any]
    #: The qualified name of the enclosing scope.
    owner: str
    access: str
    file: str


def _text(node: dict[str, Any]) -> str:
    return str((node.get("type") or {}).get("qualType") or "")


def _parameter_nodes(node: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        child
        for child in ast_inner(node)
        if isinstance(child, dict) and child.get("kind") == "ParmVarDecl"
    ]


class _Rows:
    def __init__(self, root: dict[str, Any], templates: Collection[str]) -> None:
        self._types = CanonicalTypes(root)
        self._templates = templates
        self._disputed: set[str] = set()
        self.rows: dict[str, tuple[str, str]] = {}
        self._constructors: dict[str, tuple[list[Any], str]] = {}

    def _type(self, written: str, scope: Scope, position: int) -> str | None:
        return builtin_canonical_spelling(written) or self._types.spelling(
            written, scope, position
        )

    def add(self, slot: Slot) -> None:
        node = slot.node
        place = self._types.index.places.get(str(node.get("id")))
        if place is None or node.get("parentDeclContextId") or node.get("isImplicit"):
            return
        kind = node["kind"]
        qualified = f"{slot.owner}::{node.get('name')}".removeprefix("::")
        if kind == "CXXConstructorDecl":
            self._constructor(slot, *place)
        elif kind == "CXXRecordDecl":
            self._bases(node, qualified, slot.file, *place)
        elif kind in _FUNCTIONS:
            self._function(slot, *place)
        elif kind == "VarDecl":
            if symbol := self._symbol(slot.node):
                self._named(f"variable {symbol}", slot, _text(node), *place)
        elif node.get("name"):
            family = "typedef" if kind in _ALIASES else "field"
            self._named(f"{family} {qualified}", slot, _text(node), *place)

    def _symbol(self, node: dict[str, Any]) -> str | None:
        """The symbol that a finding about *node* carries.

        A plain name is one only when no template has it too: a finding about a
        pattern carries the pattern's bare name.
        """
        symbol = undecorated_symbol(node) or str(node.get("name") or "")
        return None if symbol in self._templates else symbol

    def _function(self, slot: Slot, scope: Scope, position: int) -> None:
        if not (symbol := self._symbol(slot.node)):
            return
        written = return_type(_text(slot.node))
        self._named(f"result {symbol}", slot, written, scope, position)
        self._parameter_row(
            symbol, slot, [t for t, _ in self._parameters(slot.node, scope, position)]
        )

    def _parameter_row(self, symbol: str, slot: Slot, types: list[str | None]) -> None:
        written = [_text(p) for p in _parameter_nodes(slot.node)]
        if None in types or all(map(builtin_canonical_spelling, written)):
            return
        row = json.dumps(types + ["..."] * has_flag(slot.node, "variadic"))
        self._state(f"parameters {symbol}", row, slot.file)

    def _parameters(
        self, node: dict[str, Any], scope: Scope, position: int
    ) -> list[tuple[str | None, bool]]:
        """The type of each parameter, and whether it has a default."""
        found = []
        for child in _parameter_nodes(node):
            kind = self._type(_text(child), scope, position)
            adjusted = None if kind is None else adjusted_parameter(kind)
            found.append((adjusted, "init" in child))
        return found

    def _state(self, key: str, value: str, file: str) -> None:
        if self.rows.setdefault(CANONICAL_TYPE + key, (value, file))[0] != value:
            self._disputed.add(CANONICAL_TYPE + key)

    def _named(
        self, key: str, slot: Slot, written: str, scope: Scope, position: int
    ) -> None:
        if builtin_canonical_spelling(written) is not None:
            return
        if (canonical := self._types.spelling(written, scope, position)) is not None:
            self._state(key, canonical, slot.file)

    def _bases(
        self,
        node: dict[str, Any],
        qualified: str,
        file: str,
        scope: Scope,
        position: int,
    ) -> None:
        found = [
            [
                self._types.spelling(_text(base), scope, position),
                base.get("access"),
                has_flag(base, "isVirtual"),
            ]
            for base in node.get("bases") or ()
        ]
        if found and all(row[0] for row in found):
            self._state(f"bases {qualified}", json.dumps(found), file)

    def _constructor(self, slot: Slot, scope: Scope, position: int) -> None:
        node = slot.node
        flags = [flag for flag in _FLAGS if node.get(flag)]
        flags += [
            str(child["kind"])
            for child in ast_inner(node)
            if isinstance(child, dict) and str(child.get("kind")).endswith("Attr")
        ]
        if _text(node).endswith("noexcept"):
            flags.append("noexcept")
        rows, _ = self._constructors.setdefault(slot.owner, ([], slot.file))
        parameters = self._parameters(node, scope, position)
        rows.append([parameters, slot.access, sorted(flags)])
        if symbol := undecorated_symbol(node):
            self._parameter_row(symbol, slot, [t for t, _ in parameters])

    def finish(self) -> None:
        for owner, (rows, file) in self._constructors.items():
            if all(kind for row in rows for kind, _ in row[0]):
                value = json.dumps(sorted(rows, key=json.dumps))
                self._state(f"constructors {owner}", value, file)
        for key in self._disputed:
            del self.rows[key]
        self._types.index.release()


def canonical_type_rows(
    root: dict[str, Any],
    slots: Iterable[Slot],
    templates: Collection[str],
    wanted: Callable[[str], bool],
) -> list[tuple[str, str, str]]:
    """``(key, value, declaring header)`` of the *slots* in a *wanted* header.

    *templates* are the names of the functions and variables that are templates
    or members of one."""
    chosen = [slot for slot in slots if wanted(slot.file)]
    if not chosen:
        return []
    table = _Rows(root, templates)
    for slot in chosen:
        table.add(slot)
    table.finish()
    return [(key, *row) for key, row in table.rows.items()]
