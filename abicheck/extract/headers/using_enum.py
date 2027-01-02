# SPDX-License-Identifier: Apache-2.0
"""Direct enumerator imports observed by Clang."""

from __future__ import annotations

from typing import Any

from ...model.enum_using_bindings import MEMBER_ACCESS, RECORD_KEY, RECORD_VALUE
from ...model.vocabulary import ScopeOrigin
from ..declaration_provenance import classify_origin
from .clang.ast_inner import ast_inner
from .clang.explicit_specialization_records import (
    SpecializationContext,
    is_complete_specialization,
)
from .clang.template_param_indexes import build_template_param_indexes
from .std_reexports import _loc_file

EnumUsingRow = tuple[str, str, str]
EnumUsingRows = dict[str, list[EnumUsingRow] | None]
EnumUsingTable = dict[str, dict[str, str] | None]


def enum_using_rows(
    root: dict[str, Any], specializations: SpecializationContext | None = None
) -> EnumUsingRows:
    """Keep imports and alternate direct bindings under their lexical scope.

    None marks a scope where another qualified lookup path could exist.
    """
    rows: EnumUsingRows = {}

    def mark(scope: str, node: dict[str, Any], access: str = "") -> None:
        existing = rows.setdefault(scope, [])
        if existing is None:
            return
        name, target = node.get("name"), ""
        ref = node.get("target")
        if node.get("kind") == "UsingShadowDecl" and isinstance(ref, dict):
            name = ref.get("name")
            if ref.get("kind") == "EnumConstantDecl":
                qual = ref.get("type")
                owner = qual.get("qualType") if isinstance(qual, dict) else None
                if isinstance(owner, str) and owner and isinstance(name, str):
                    target = f"{owner.removeprefix('::')}::{name}"
                    if access:
                        target = f"{access}:{target}"
        if isinstance(name, str) and name:
            existing.append((name, target, _loc_file(node, "")))

    def unscoped_enumerators(scope: str, node: dict[str, Any]) -> None:
        if node.get("kind") == "EnumDecl" and not node.get("scopedEnumTag"):
            for member in ast_inner(node):
                if (
                    isinstance(member, dict)
                    and member.get("kind") == "EnumConstantDecl"
                ):
                    mark(scope, member)

    def record(scope: str, node: dict[str, Any]) -> None:
        if not node.get("completeDefinition"):
            rows.setdefault(scope, None)
            return
        tag = node.get("tagUsed")
        members = [child for child in ast_inner(node) if isinstance(child, dict)]
        if tag not in {"class", "struct"} or any(
            child.get("kind") in {"FinalAttr", "IndirectFieldDecl"} for child in members
        ):
            rows[scope] = None
            return
        inherited: list[EnumUsingRow] = []
        for base in node.get("bases") or ():
            type_spec = base.get("type", {})
            name = type_spec.get("desugaredQualType") or type_spec.get("qualType")
            bindings = rows.get(name) if isinstance(name, str) else None
            if not bindings or bindings[0][:2] != (RECORD_KEY, RECORD_VALUE):
                rows[scope] = None
                return
            inherited.extend((member, "", path) for member, _, path in bindings[1:])
        rows[scope] = [(RECORD_KEY, RECORD_VALUE, _loc_file(node, "")), *inherited]
        access = "private" if tag == "class" else "public"
        for child in members:
            if child.get("kind") == "AccessSpecDecl":
                written_access = child.get("access")
                if (
                    not isinstance(written_access, str)
                    or written_access not in MEMBER_ACCESS
                ):
                    rows[scope] = None
                    return
                access = written_access
            elif not child.get("isImplicit") or child.get("kind") == "UsingShadowDecl":
                mark(scope, child, access)
                unscoped_enumerators(scope, child)

    def specialized_record(scope: str, name: str, node: dict[str, Any]) -> None:
        if not is_complete_specialization(node):
            return
        nonlocal specializations
        if specializations is None:
            specializations = SpecializationContext(
                root, build_template_param_indexes(root)
            )
        namespace = tuple(scope.split("::")) if scope else ()
        owner, _, _, spelling, scope_known = specializations.resolve(
            node, name, namespace, (), namespace
        )
        if scope_known and spelling is not None:
            record("::".join((*owner, spelling)), node)

    # A list, not a recursive closure: a function that names itself is a cycle,
    # which would hold the tree until a collection.
    pending = [(child, "") for child in reversed(ast_inner(root))]
    while pending:
        child, scope = pending.pop()
        if not isinstance(child, dict):
            continue
        kind, name = child.get("kind"), child.get("name")
        if kind == "NamespaceDecl":
            if child.get("isInline") or not name:
                rows[scope] = None
            if isinstance(name, str) and name:
                nested = f"{scope}::{name}" if scope else name
                if not scope and (name == "std" or name.startswith("_")):
                    rows[nested] = None
                else:
                    pending.extend((c, nested) for c in reversed(ast_inner(child)))
        elif kind in {"LinkageSpecDecl", "ExportDecl"}:
            pending.extend((c, scope) for c in reversed(ast_inner(child)))
        elif kind in {"UsingDirectiveDecl", "ImportDecl"}:
            rows[scope] = None
        elif kind == "NamespaceAliasDecl" and isinstance(name, str):
            rows[f"{scope}::{name}" if scope else name] = None
        elif kind == "ClassTemplateSpecializationDecl" and isinstance(name, str):
            specialized_record(scope, name, child)
        elif kind in {
            "UsingShadowDecl",
            "VarDecl",
            "FunctionDecl",
            "TypedefDecl",
            "TypeAliasDecl",
            "CXXRecordDecl",
            "EnumDecl",
        }:
            mark(scope, child)
            if isinstance(name, str) and name:
                qualified = f"{scope}::{name}" if scope else name
                if kind == "CXXRecordDecl":
                    record(qualified, child)
                elif kind in {"TypeAliasDecl", "TypedefDecl"}:
                    rows[qualified] = None
            unscoped_enumerators(scope, child)
    return rows


def public_enum_using_table(
    rows: EnumUsingRows,
    headers: list[tuple[str, ...]],
    directories: list[tuple[str, ...]],
) -> EnumUsingTable:
    """Keep public import targets. Other declarations establish name presence."""
    result: EnumUsingTable = {}
    for scope, entries in rows.items():
        if entries is None:
            result[scope] = None
            continue
        bindings: dict[str, str] = {}
        for name, target, header in entries:
            public = (
                target
                and header
                and classify_origin(header, headers, directories, have_public_set=True)
                is ScopeOrigin.PUBLIC_HEADER
            )
            if public:
                bindings[name] = target
            else:
                bindings.setdefault(name, "")
        result[scope] = None if bindings.get(RECORD_KEY) == "" else bindings
    return result


def valid_enum_using_rows(raw: Any) -> bool:
    return isinstance(raw, dict) and all(
        isinstance(scope, str)
        and (
            rows is None
            or (
                isinstance(rows, list)
                and all(
                    isinstance(row, list)
                    and len(row) == 3
                    and all(isinstance(part, str) for part in row)
                    for row in rows
                )
            )
        )
        for scope, rows in raw.items()
    )
