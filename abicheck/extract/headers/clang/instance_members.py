# SPDX-License-Identifier: Apache-2.0
"""The members of class template instances, by the id of their declaration.

A using-declaration that names a member of ``Base<int>`` points at the
instance's own declaration, which no pattern records.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import Any

from ....model.source_name_table import CONSTRUCTOR, Member
from .ast_inner import ast_inner
from .context import undecorated_symbol
from .written_parameters import parameter_list

__all__ = ["enumerators", "instance_members"]

_FUNCTIONS = frozenset(
    {"FunctionDecl", "CXXConstructorDecl", "CXXMethodDecl", "CXXConversionDecl"}
)
_TYPES = frozenset(
    {
        "CXXRecordDecl",
        "ClassTemplateDecl",
        "EnumDecl",
        "TypedefDecl",
        "TypeAliasDecl",
        "TypeAliasTemplateDecl",
    }
)
_VALUES = frozenset({"FieldDecl", "VarDecl", "EnumConstantDecl"})

#: ``(declaration id, the member it declares)``.
Declared = tuple[str, Member]


def enumerators(node: dict[str, Any], owner: str, access: str) -> Iterator[Declared]:
    """The constants of a class's enumeration, which are members of the class."""
    for child in ast_inner(node):
        if child.get("kind") == "EnumConstantDecl":
            name = str(child.get("name"))
            yield str(child.get("id")), ("variable", owner, name, "", "", access)


def instance_members(
    instances: Iterable[tuple[str, dict[str, Any]]],
) -> Iterator[Declared]:
    """The members of each ``(class template, instance)``."""
    for owner, node in instances:
        access = "private" if node.get("tagUsed") == "class" else "public"
        for child in ast_inner(node):
            kind, name = child.get("kind"), str(child.get("name") or "")
            key = str(child.get("id"))
            if kind == "AccessSpecDecl":
                access = str(child.get("access") or access)
            elif kind in _FUNCTIONS and not child.get("isImplicit"):
                name = CONSTRUCTOR if kind == "CXXConstructorDecl" else name
                parameters, suffix = parameter_list(child, ())
                params = f"({', '.join(parameters)}){suffix}"
                symbol = undecorated_symbol(child) or ""
                yield key, ("function", owner, name, params, symbol, access)
            elif kind in _TYPES | _VALUES and name:
                form = "type" if kind in _TYPES else "variable"
                yield key, (form, owner, name, "", "", access)
            if kind == "EnumDecl":
                yield from enumerators(child, owner, access)
