# SPDX-License-Identifier: Apache-2.0
"""Resolve exact member-pointer parameter types from Clang evidence."""

from __future__ import annotations

import re
from typing import Any, TypedDict

from ....model.callback_noexcept import callable_pointer_type
from ....model.member_pointer_reference import (
    DirectMemberPointerParameter,
    direct_member_pointer_parameter,
)
from .ast_inner import ast_inner
from .callable_alias_types import (
    member_pointer_owner_id,
    named_type_declarations,
    record_alias_target_id,
)
from .lexical_declarations import LexicalDeclarationIndex
from .nested_callable_aliases import render_member_pointer_parameter

_ALIAS_WRAPPER = re.compile(
    r"(?P<before>(?:(?:const|volatile)\s+)*)"
    r"(?P<alias>(?:::)?[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*)"
    r"(?P<after>(?:\s+(?:const|volatile)\b)*)\s*"
    r"(?:(?P<ref>&&?)|(?P<pointer>\*)\s*(?:(?:const|volatile)\b\s*)*)"
)
_REFERENCE_KIND = {"&": "LValueReferenceType", "&&": "RValueReferenceType"}
_RECORD_KINDS = {"CXXRecordDecl", "RecordDecl"}
_NAMED_KINDS = _RECORD_KINDS | {"EnumDecl"}


class MemberPointerParameterFacts(TypedDict, total=False):
    member_pointer_owner: str | None
    resolved_member_pointer_reference: str | None
    resolved_member_pointer_type: str | None


class MemberPointerReferences:
    """Resolve member-pointer aliases and names in ordinary namespaces and classes."""

    def __init__(self, root: dict[str, Any]) -> None:
        self._root = root
        self._lexical: LexicalDeclarationIndex | None = None
        self._by_id: dict[str, dict[str, Any]] = {}
        self._direct: dict[tuple[str, ...], dict[str, Any]] = {}
        self._named_types: dict[str, str] = {}
        self._named_kinds: dict[str, str] = {}
        self._nominal_aliases: dict[tuple[str, ...], str] = {}
        self._unspelled_owners: set[str] = set()
        self._indexed = False

    def _index_aliases(self) -> None:
        for name, node in named_type_declarations(
            self._root, include_records=True, include_unnamed_namespaces=True
        ):
            if "" in name:
                self._unspelled_owners.add(name[-1])
                continue
            alias_id = node.get("id")
            if not isinstance(alias_id, str):
                continue
            if (kind := node.get("kind")) in _NAMED_KINDS:
                qualified = "::".join(name)
                self._named_types[alias_id] = qualified
                self._named_kinds[qualified] = kind
                continue
            if (
                target := record_alias_target_id(node, cv_unqualified=True)
            ) is not None:
                self._nominal_aliases[name] = target
            if (evidence := member_pointer_owner_id(node)) is None:
                continue
            self._by_id[alias_id] = node
            if not evidence[1]:
                self._direct[name] = node
        self._indexed = True

    def resolve_direct(
        self, spelling: str, function: dict[str, Any], scope: tuple[str, ...]
    ) -> DirectMemberPointerParameter | None:
        if function.get("parentDeclContextId"):
            return None
        if not self._indexed:
            self._index_aliases()
        return direct_member_pointer_parameter(
            spelling,
            resolve_name=lambda name: self._named_type(
                name, function, scope, _NAMED_KINDS, resolve_alias=True
            ),
            resolve_owner=lambda name: self._direct_owner(name, function),
        )

    def _direct_owner(self, name: str, function: dict[str, Any]) -> str | None:
        # Clang prints the owner's declaration path, but can erase an unnamed
        # namespace entirely. An unrooted namesake is then no identity evidence.
        if (
            not name.startswith("::")
            and name.rsplit("::", 1)[-1] in self._unspelled_owners
        ):
            return None
        return self._named_type(
            f"::{name.removeprefix('::')}", function, (), _RECORD_KINDS
        )

    def _named_type(
        self,
        name: str,
        function: dict[str, Any],
        scope: tuple[str, ...],
        kinds: set[str],
        *,
        resolve_alias: bool = False,
    ) -> str | None:
        if not self._indexed:
            self._index_aliases()
        if self._lexical is None:
            self._lexical = LexicalDeclarationIndex(self._root)
        path = self._lexical.visible_name_path(name, scope, function)
        if path is None:
            if (
                not resolve_alias
                or (
                    target := self._lexical.specialization_member_record_id(
                        name, scope, function
                    )
                )
                is None
            ):
                return None
            resolved = self._named_types.get(target, "")
        else:
            resolved = "::".join(path)
            if (
                resolve_alias
                and (target := self._nominal_aliases.get(path)) is not None
            ):
                resolved = self._named_types.get(target, resolved)
        return resolved if self._named_kinds.get(resolved) in kinds else None

    def resolve(
        self,
        parameter: dict[str, Any],
        function: dict[str, Any],
        scope: tuple[str, ...],
        *,
        by_value: bool = False,
    ) -> str | None:
        info = parameter.get("type", {})
        written = info.get("qualType", "")
        # Relative names must be resolved in their written scope. A desugared
        # spelling can have dropped the original qualification.
        spelling = written if scope else info.get("desugaredQualType", written)
        alias_id = info.get("typeAliasDeclId")
        if not alias_id and "::*" in spelling:
            direct = self.resolve_direct(spelling, function, scope)
            return (
                direct.spelling
                if direct is not None
                and direct.is_reference != by_value
                and (not by_value or callable_pointer_type(direct.spelling) is None)
                else None
            )
        if not alias_id and "*" not in spelling and not spelling.endswith("&"):
            return None
        if not self._indexed:
            self._index_aliases()
        if alias_id:
            alias = self._by_id.get(alias_id)
            return (
                render_member_pointer_parameter(
                    ast_inner(alias)[0], self._named_types, by_value=by_value
                )
                if alias
                else None
            )
        if function.get("parentDeclContextId"):
            return None
        match = _ALIAS_WRAPPER.fullmatch(spelling)
        if match is None or bool(match["pointer"]) != by_value:
            return None
        if self._lexical is None:
            self._lexical = LexicalDeclarationIndex(self._root)
        name = self._lexical.visible_name_path(match["alias"], scope, function)
        if name is None or (named := self._direct.get(name)) is None:
            return None
        alias_scope = name[:-1]
        if not self._lexical.file_scope_alias_visible(alias_scope, named, function):
            return None
        target = ast_inner(named)[0]
        qualifiers = (*match["before"].split(), *match["after"].split())
        if qualifiers:
            target = {
                "kind": "QualType",
                "qualifiers": " ".join(qualifiers),
                "inner": [target],
            }
        return render_member_pointer_parameter(
            {
                "kind": "PointerType" if by_value else _REFERENCE_KIND[match["ref"]],
                "inner": [target],
            },
            self._named_types,
            by_value=by_value,
        )
