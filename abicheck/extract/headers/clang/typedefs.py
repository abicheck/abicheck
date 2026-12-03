# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Typedef facts of the clang JSON-AST header frontend (schema v69).

Each typedef's target ABI fact is keyed like ``AbiSnapshot.typedefs_qualified``
and read from the desugared spelling, so a typedef of a builtin carries that
builtin's fact. The parser supplies its typedef entries, qualifier and builtin
layout through the :class:`TypedefSource` protocol, which keeps this module
free of an import of ``dumper_clang``.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Protocol

from ....model.abi_fundamental import AbiFundamental
from ....model.fact import Fact
from ....model.fundamental_type import is_fundamental_type_spelling
from ...builtin_abi import builtin_type_fact
from ..pack_index_returns import wrap_pack_index_return
from .ast_inner import ast_inner
from .context import _Decl, is_builtin_file
from .qualifiers import desugared_qualtype

if TYPE_CHECKING:
    from ...builtin_abi import BuiltinAbi

__all__ = [
    "TypedefSource",
    "declared_typedef_facts",
    "typedef_abi_facts",
    "typedef_underlying",
]


class TypedefSource(Protocol):
    """What :func:`typedef_abi_facts` reads from the parser that owns the walk."""

    builtin_abi: BuiltinAbi | None

    @property
    def _typedefs(self) -> Sequence[_Decl]: ...

    def _qualified(self, entry: _Decl) -> str: ...


def typedef_underlying(node: dict[str, Any]) -> str:
    """The written target, or a concretely selected pack-index type."""
    type_obj = node.get("type")
    if not isinstance(type_obj, dict):
        return ""
    return pack_index_alias_target(node) or str(
        type_obj.get("qualType") or type_obj.get("desugaredQualType") or ""
    )


def pack_index_alias_target(node: dict[str, Any]) -> str | None:
    """Read a concrete pack-index target supported by the header readers.

    Follow only transparent type wrappers. A pack index in an ordinary
    template argument is a different type from that of the alias itself.
    """
    if node.get("kind") not in {"TypeAliasDecl", "TypedefDecl"}:
        return None
    type_obj = node.get("type")
    target = type_obj.get("desugaredQualType") if isinstance(type_obj, dict) else None
    if not isinstance(target, str) or not target:
        return None
    stack = list(ast_inner(node))
    while stack:
        child = stack.pop()
        if not isinstance(child, dict):
            continue
        kind = child.get("kind")
        if kind == "PackIndexingType":
            if is_fundamental_type_spelling(target) or _selects_callable_pointer(child):
                return target
        if kind in _PACK_ALIAS_WRAPPERS:
            stack.extend(ast_inner(child))
    return None


_PACK_ALIAS_WRAPPERS = {"ElaboratedType", "TemplateSpecializationType", "TypedefType"}
_RETURN_ALIAS_MODIFIERS = {"QualType", "PointerType", "ConstantArrayType"}


def decorated_pack_return_alias(node: dict[str, Any]) -> str | None:
    """Apply one modifier from a declared return alias to its selected callable."""
    if node.get("kind") not in {"TypeAliasDecl", "TypedefDecl"}:
        return None
    pending: list[tuple[Any, dict[str, Any] | None]] = [
        (child, None) for child in ast_inner(node)
    ]
    while pending:
        child, modifier = pending.pop()
        if not isinstance(child, dict):
            continue
        kind = child.get("kind")
        if (
            kind == "PackIndexingType"
            and modifier is not None
            and _selects_callable_pointer(child)
        ):
            spelling = (child.get("type") or {}).get("qualType")
            if isinstance(spelling, str):
                return _apply_return_modifier(spelling, modifier)
        if kind in _PACK_ALIAS_WRAPPERS:
            pending.extend((n, modifier) for n in ast_inner(child))
        elif modifier is None and kind in _RETURN_ALIAS_MODIFIERS:
            pending.extend((n, child) for n in ast_inner(child))
    return None


def _apply_return_modifier(target: str, modifier: dict[str, Any]) -> str | None:
    kind = modifier.get("kind")
    if kind == "PointerType":
        return wrap_pack_index_return(target, "*")
    if kind == "ConstantArrayType":
        extent = modifier.get("size")
        if isinstance(extent, int):
            return wrap_pack_index_return(target, "", extent=extent)
        return None
    qualifiers = (modifier.get("qualifiers") or "").split()
    if qualifiers and set(qualifiers) <= {"const", "volatile"}:
        return wrap_pack_index_return(target, "", tuple(qualifiers))
    return None


_SELECTION_WRAPPERS = {
    "ElaboratedType",
    "ParenType",
    "QualType",
    "SubstTemplateTypeParmType",
    "TypedefType",
}
_POINTER_CHILDREN = {"PointerType": 1, "MemberPointerType": 2}


def _selected_type(node: dict[str, Any]) -> dict[str, Any]:
    while node.get("kind") in _SELECTION_WRAPPERS:
        children = ast_inner(node)
        if len(children) != 1 or not isinstance(children[0], dict):
            return {}
        node = children[0]
    return node


def _selects_callable_pointer(pack: dict[str, Any]) -> bool:
    # The pack and the index precede the selected type. A dependent index
    # has only the first two children, so its possible elements prove nothing.
    children = ast_inner(pack)
    if len(children) != 3 or not isinstance(children[-1], dict):
        return False
    pointer = _selected_type(children[-1])
    pointees = ast_inner(pointer)
    return (
        len(pointees) == _POINTER_CHILDREN.get(pointer.get("kind", ""))
        and isinstance(pointees[-1], dict)
        and _selected_type(pointees[-1]).get("kind") == "FunctionProtoType"
    )


def typedef_abi_facts(parser: TypedefSource) -> dict[str, Fact[AbiFundamental]]:
    """Each user typedef's target ABI fact, keyed by its qualified name."""
    out: dict[str, Fact[AbiFundamental]] = {}
    for entry in parser._typedefs:
        if is_builtin_file(entry.file):
            continue
        if not str(entry.node.get("name", "")):
            continue
        fact = builtin_type_fact(desugared_qualtype(entry.node), parser.builtin_abi)
        if fact is not None:
            out[parser._qualified(entry)] = fact
    return out


def declared_typedef_facts(
    parser: TypedefSource,
) -> dict[str, Fact[AbiFundamental] | None]:
    """Every user typedef's qualified name -> its target's ABI fact, or
    ``None`` when the target has none (a record, an enum, a pointer).

    :func:`typedef_abi_facts` keeps only the typedefs that have a fact; a
    name lookup needs the others too, so a nearer typedef without a fact
    shadows an outer same-named one that has one.
    """
    out: dict[str, Fact[AbiFundamental] | None] = {}
    for entry in parser._typedefs:
        if is_builtin_file(entry.file) or not str(entry.node.get("name", "")):
            continue
        out[parser._qualified(entry)] = builtin_type_fact(
            desugared_qualtype(entry.node), parser.builtin_abi
        )
    return out
