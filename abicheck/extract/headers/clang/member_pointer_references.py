# SPDX-License-Identifier: Apache-2.0
"""Resolve one reference to a member-pointer value from Clang type nodes."""

from __future__ import annotations

import re
from typing import Any, TypedDict

from ....model.member_pointer_reference import (
    DirectMemberPointerReference,
    direct_member_pointer_reference,
)
from .ast_inner import ast_inner
from .callable_alias_types import member_pointer_owner_id, named_type_declarations
from .lexical_declarations import LexicalDeclarationIndex
from .nested_callable_aliases import render_member_pointer_reference

_ALIAS_REFERENCE = re.compile(
    r"(?P<before>(?:(?:const|volatile)\s+)*)"
    r"(?P<alias>(?:::)?[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*)"
    r"(?P<after>(?:\s+(?:const|volatile)\b)*)\s*(?P<ref>&&?)"
)
_REFERENCE_KIND = {"&": "LValueReferenceType", "&&": "RValueReferenceType"}
_RECORD_KINDS = {"CXXRecordDecl", "RecordDecl"}
_NAMED_KINDS = _RECORD_KINDS | {"EnumDecl"}


class MemberPointerParameterFacts(TypedDict, total=False):
    member_pointer_owner: str | None
    resolved_member_pointer_reference: str | None


class MemberPointerReferences:
    """Resolve an AST alias or an earlier named type used at file scope."""

    def __init__(self, root: dict[str, Any]) -> None:
        self._root = root
        self._lexical: LexicalDeclarationIndex | None = None
        self._by_id: dict[str, dict[str, Any]] = {}
        self._direct: dict[tuple[str, ...], dict[str, Any]] = {}
        self._named_types: dict[str, str] = {}
        self._named_kinds: dict[str, str] = {}
        self._indexed = False

    def _index_aliases(self) -> None:
        for name, node in named_type_declarations(self._root, include_records=True):
            alias_id = node.get("id")
            if not isinstance(alias_id, str):
                continue
            if (kind := node.get("kind")) in _NAMED_KINDS:
                qualified = "::".join(name)
                self._named_types[alias_id] = qualified
                self._named_kinds[qualified] = kind
                continue
            if (evidence := member_pointer_owner_id(node)) is None:
                continue
            self._by_id[alias_id] = node
            if not evidence[1]:
                self._direct[name] = node
        self._indexed = True

    def resolve_direct(
        self, spelling: str, function: dict[str, Any], scope: tuple[str, ...]
    ) -> DirectMemberPointerReference | None:
        if scope or function.get("parentDeclContextId"):
            return None
        reference = direct_member_pointer_reference(spelling)
        if reference is None:
            return None
        if not self._indexed:
            self._index_aliases()
        if self._named_kinds.get(reference.owner) not in _RECORD_KINDS:
            return None
        names = [reference.owner]
        if reference.named_element is not None:
            if reference.named_element not in self._named_kinds:
                return None
            names.append(reference.named_element)
        if self._lexical is None:
            self._lexical = LexicalDeclarationIndex(self._root)
        return (
            reference
            if all(
                self._lexical.file_scope_name_visible(tuple(name.split("::")), function)
                for name in names
            )
            else None
        )

    def resolve(
        self,
        parameter: dict[str, Any],
        function: dict[str, Any],
        scope: tuple[str, ...],
    ) -> str | None:
        info = parameter.get("type", {})
        spelling = info.get("desugaredQualType", info.get("qualType", ""))
        alias_id = info.get("typeAliasDeclId")
        if not alias_id and "::*" in spelling:
            direct = self.resolve_direct(spelling, function, scope)
            return direct.spelling if direct is not None else None
        if not spelling.endswith("&"):
            if not alias_id or "::*" not in spelling:
                return None
        if not self._indexed:
            self._index_aliases()
        if alias_id:
            alias = self._by_id.get(alias_id)
            return (
                render_member_pointer_reference(ast_inner(alias)[0], self._named_types)
                if alias
                else None
            )
        if scope or function.get("parentDeclContextId"):
            return None
        match = _ALIAS_REFERENCE.fullmatch(spelling)
        if match is None:
            return None
        name = tuple(match["alias"].removeprefix("::").split("::"))
        named = self._direct.get(name)
        if named is None:
            return None
        if self._lexical is None:
            self._lexical = LexicalDeclarationIndex(self._root)
        alias_scope = name[:-1]
        if not self._lexical.file_scope_alias_visible(alias_scope, named, function):
            return None
        if (alias_scope, name[-1]) not in self._lexical.bindings:
            return None  # The alias is a class member, outside this lexical join.
        target = ast_inner(named)[0]
        qualifiers = (*match["before"].split(), *match["after"].split())
        if qualifiers:
            target = {
                "kind": "QualType",
                "qualifiers": " ".join(qualifiers),
                "inner": [target],
            }
        return render_member_pointer_reference(
            {"kind": _REFERENCE_KIND[match["ref"]], "inner": [target]},
            self._named_types,
        )
