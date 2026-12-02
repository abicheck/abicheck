# SPDX-License-Identifier: Apache-2.0
"""Namespace-scope enumerator imports observed by Clang."""

from __future__ import annotations

from typing import Any

from ...model.vocabulary import ScopeOrigin
from ..declaration_provenance import classify_origin
from .clang.ast_inner import ast_inner
from .std_reexports import _loc_file

EnumUsingRows = dict[str, list[tuple[str, str, str]] | None]
EnumUsingTable = dict[str, dict[str, str] | None]


def enum_using_rows(root: dict[str, Any]) -> EnumUsingRows:
    """Keep imports and alternate direct bindings under their lexical namespace.

    None marks a scope where another qualified lookup path could exist.
    """
    rows: EnumUsingRows = {}

    def mark(scope: str, node: dict[str, Any]) -> None:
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
        if isinstance(name, str) and name:
            existing.append((name, target, _loc_file(node, "")))

    def walk(node: dict[str, Any], scope: str = "") -> None:
        for child in ast_inner(node):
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
                        walk(child, nested)
            elif kind in {"LinkageSpecDecl", "ExportDecl"}:
                walk(child, scope)
            elif kind in {"UsingDirectiveDecl", "ImportDecl"}:
                rows[scope] = None
            elif kind == "NamespaceAliasDecl" and isinstance(name, str):
                rows[f"{scope}::{name}" if scope else name] = None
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
                if (
                    kind in {"CXXRecordDecl", "TypeAliasDecl", "TypedefDecl"}
                    and isinstance(name, str)
                    and name
                ):
                    rows[f"{scope}::{name}" if scope else name] = None
                if kind == "EnumDecl" and not child.get("scopedEnumTag"):
                    for member in ast_inner(child):
                        if (
                            isinstance(member, dict)
                            and member.get("kind") == "EnumConstantDecl"
                        ):
                            mark(scope, member)

    walk(root)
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
        result[scope] = bindings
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
