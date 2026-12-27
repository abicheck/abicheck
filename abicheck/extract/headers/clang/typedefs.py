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

import re
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Protocol

from ....model.abi_fundamental import AbiFundamental
from ....model.c_typeof import direct_typeof_desugaring
from ....model.fact import Fact
from ....model.fundamental_type import is_fundamental_type_spelling
from ...builtin_abi import builtin_type_fact
from ...nested_aggregate import declarator, nested_member_type, unnamed_enum_type
from ..pack_index_returns import AliasReturnModifier, PackIndexReturn, ReturnIndirection
from .ast_inner import ast_inner
from .base_resolution import resolver_for
from .callable_alias_types import named_type_declarations, record_alias_target_id
from .context import _Decl, is_builtin_file
from .embedded_aggregates import BitWidth, variable_embedded_aggregates
from .qualifiers import desugared_qualtype

if TYPE_CHECKING:
    from ...builtin_abi import BuiltinAbi

__all__ = [
    "TypedefSource",
    "declared_typedef_facts",
    "resolved_record_alias_targets",
    "typedef_abi_facts",
    "typedef_targets",
    "typedef_underlying",
]

#: Not a callable that only mentions an enum.
_ENUM_TARGET = re.compile(r"(?:(?:const|volatile) )*enum [^()]*\([^()]*\)[^()]*$")


class TypedefSource(Protocol):
    """What :func:`typedef_abi_facts` reads from the parser that owns the walk."""

    builtin_abi: BuiltinAbi | None

    @property
    def _typedefs(self) -> Sequence[_Decl]: ...

    def _qualified(self, entry: _Decl) -> str: ...

    def _base_lookup_index(self) -> dict[str, dict[str, Any]]: ...


def typedef_underlying(node: dict[str, Any]) -> str:
    """The written target, or a concrete compiler type transformation."""
    type_obj = node.get("type")
    if not isinstance(type_obj, dict):
        return ""
    written = str(type_obj.get("qualType") or "")
    desugared = str(type_obj.get("desugaredQualType") or "")
    if desugared and desugared != written and _is_resolved_unary_transform(node):
        return desugared
    return (
        pack_index_alias_target(node)
        or direct_typeof_desugaring(written, desugared)
        or written
        or desugared
    )


def typedef_targets(
    named: list[tuple[_Decl, str]], records: list[_Decl], bit_width: BitWidth
) -> list[tuple[_Decl, str, str]]:
    """*named* typedefs, each with the type it stands for.

    One that reaches an unnamed type through a declarator is spelled by what
    that type holds: nothing else in the snapshot records it.
    """
    shapes = variable_embedded_aggregates(records, [e for e, _ in named], bit_width)
    found = []
    for entry, name in named:
        target = typedef_underlying(entry.node) or "?"
        around = declarator(target)
        if around and (shape := shapes.get(id(entry.node))) is not None:
            target = nested_member_type(shape, around)
        elif around and _ENUM_TARGET.match(target):
            target = unnamed_enum_type(target)
        found.append((entry, name, target))
    return found


def _is_resolved_unary_transform(node: dict[str, Any]) -> bool:
    children = ast_inner(node)
    if len(children) != 1 or not isinstance(children[0], dict):
        return False
    target = _selected_type(children[0])
    return (
        target.get("kind") == "UnaryTransformType"
        and not target.get("isDependent")
        and len(ast_inner(target)) == 2
    )


def resolved_record_alias_targets(
    root: dict[str, Any], *, by_id: bool = False
) -> dict[str, str]:
    """The named record Clang bound each alias to, keyed by name or AST ID."""
    records: dict[str, tuple[str, ...]] = {}
    aliases: dict[str, dict[str, Any]] = {}
    repeated: set[str] = set()
    for scope, node in named_type_declarations(
        root, include_records=True, include_unnamed_namespaces=True
    ):
        if not all(part.isidentifier() for part in scope):
            continue
        kind = node.get("kind")
        if kind in ("CXXRecordDecl", "RecordDecl"):
            if isinstance(decl_id := node.get("id"), str):
                records[decl_id] = scope
        elif kind in ("TypedefDecl", "TypeAliasDecl"):
            key = node.get("id") if by_id else "::".join(scope)
            if not isinstance(key, str):
                continue
            if key in aliases:
                repeated.add(key)
            aliases[key] = node

    targets: dict[str, str] = {}
    for name, node in aliases.items():
        if name in repeated:
            continue
        # A plain qualified name excludes CV, indirection, template arguments,
        # and declarators that naming the referenced record alone would erase.
        parts = typedef_underlying(node).removeprefix("::").split("::")
        if len(parts) < 2 or not all(part.isidentifier() for part in parts):
            continue
        record_id = record_alias_target_id(node, cv_unqualified=True)
        if record_id is not None and (target := records.get(record_id)):
            if parts[-1] == target[-1]:
                targets[name] = "::".join(target)
    return targets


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
_RETURN_ALIAS_INDIRECTION: dict[str, ReturnIndirection] = {
    "PointerType": "*",
    "LValueReferenceType": "&",
    "RValueReferenceType": "&&",
}
_RETURN_ALIAS_MODIFIERS = {
    "QualType",
    "ConstantArrayType",
    "IncompleteArrayType",
} | _RETURN_ALIAS_INDIRECTION.keys()


def decorated_pack_return_alias(node: dict[str, Any]) -> PackIndexReturn | None:
    """Read the ordered modifiers between a return alias and its selected callable."""
    if node.get("kind") not in {"TypeAliasDecl", "TypedefDecl"}:
        return None
    pending: list[tuple[Any, tuple[AliasReturnModifier, ...]]] = [
        (child, ()) for child in ast_inner(node)
    ]
    while pending:
        child, modifiers = pending.pop()
        if not isinstance(child, dict):
            continue
        kind = child.get("kind")
        if (
            kind == "PackIndexingType"
            and modifiers
            and _selects_callable_pointer(child)
        ):
            spelling = (child.get("type") or {}).get("qualType")
            if isinstance(spelling, str) and spelling:
                return PackIndexReturn(spelling, tuple(reversed(modifiers)))
        if kind in _PACK_ALIAS_WRAPPERS:
            pending.extend((n, modifiers) for n in ast_inner(child))
        elif kind in _RETURN_ALIAS_MODIFIERS:
            if (modifier := _return_alias_modifier(child)) is not None:
                pending.extend((n, (*modifiers, modifier)) for n in ast_inner(child))
    return None


def _return_alias_modifier(node: dict[str, Any]) -> AliasReturnModifier | None:
    kind = node.get("kind")
    if isinstance(kind, str) and (indirection := _RETURN_ALIAS_INDIRECTION.get(kind)):
        return indirection
    if kind == "ConstantArrayType":
        extent = node.get("size")
        return extent if type(extent) is int and extent > 0 else None
    if kind == "IncompleteArrayType":
        return "[]"
    spelling = node.get("qualifiers")
    qualifiers = tuple(spelling.split()) if isinstance(spelling, str) else ()
    if qualifiers and set(qualifiers) <= {"const", "volatile"}:
        return qualifiers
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


class DeclaredTypedefFacts(dict[str, Fact[AbiFundamental] | None]):
    """:func:`declared_typedef_facts` with the place of each first declaration."""

    def __init__(self) -> None:
        super().__init__()
        self.first: dict[str, int] = {}


def declared_typedef_facts(parser: TypedefSource) -> DeclaredTypedefFacts:
    """Every user typedef's qualified name -> its target's ABI fact, or
    ``None`` when the target has none (a record, an enum, a pointer).

    :func:`typedef_abi_facts` keeps only the typedefs that have a fact; a
    name lookup needs the others too, so a nearer typedef without a fact
    shadows an outer same-named one that has one. A class also answers for the
    typedefs of its bases, which lookup finds before an enclosing scope's
    ([class.member.lookup]).
    """
    out = DeclaredTypedefFacts()
    for place, entry in enumerate(parser._typedefs):
        if is_builtin_file(entry.file) or not str(entry.node.get("name", "")):
            continue
        name = parser._qualified(entry)
        out.first.setdefault(name, place)
        out[name] = builtin_type_fact(
            desugared_qualtype(entry.node), parser.builtin_abi
        )
    _add_inherited(out, parser._base_lookup_index())
    return out


def _add_inherited(
    facts: dict[str, Fact[AbiFundamental] | None],
    records: dict[str, dict[str, Any]],
) -> None:
    """Add each class's inherited typedefs under the class's own name."""
    members: dict[str, dict[str, Fact[AbiFundamental] | None]] = {}
    for key, fact in facts.items():
        owner, _, name = key.rpartition("::")
        if owner in records:
            members.setdefault(owner, {})[name] = fact
    if not members:
        return
    resolver = resolver_for(records)
    waiting = list(reversed(records))
    bases: dict[str, list[str]] = {}
    while waiting:
        key = waiting[-1]
        if key not in bases:
            # The bases first; each class is opened once.
            named = (resolver.resolve(b, key) for b in records[key].get("bases") or ())
            bases[key] = [base for base in named if base]
            waiting.extend(base for base in bases[key] if base not in bases)
            continue
        waiting.pop()
        for base in bases[key]:
            for name, fact in list(members.get(base, {}).items()):
                own = members.setdefault(key, {})
                if name not in own:
                    own[name] = facts[f"{key}::{name}"] = fact
