# SPDX-License-Identifier: Apache-2.0
"""Public declarations CastXML omits: deleted methods and friend comparisons, and
the literal operators of a namespace."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from ....model.fact import Fact
from ....model.identity import InlineNamespace, Namespace, Record, ScopePath
from ....model.source_contract_evidence import (
    CLANG_DELETED_DEFAULTED_EQUALITY,
    CLANG_DELETED_DEFAULTED_HIDDEN_ORDERING,
)
from .ast_inner import ast_inner
from .context import has_explicit_asm_label, undecorated_symbol

DeletedDeclarationRows = list[tuple[list[str], str, dict[str, Any]]]
_COMPARISONS = {"operator<=>", "operator=="}


def defaulted_comparison_deleted(
    node: dict[str, Any], *, in_friend: bool = False
) -> bool:
    if node.get("explicitlyDefaulted") != "deleted":
        return False
    if node.get("kind") == "CXXMethodDecl":
        return node.get("name") in _COMPARISONS
    return (
        in_friend
        and node.get("kind") == "FunctionDecl"
        and node.get("name") in _COMPARISONS
        and (not node.get("isImplicit") or generated_equality(node, in_friend=True))
    )


def record_defaulted_deletion(
    node: dict[str, Any], in_friend: bool, surface_facts: dict[str, Any]
) -> bool:
    deleted = defaulted_comparison_deleted(node, in_friend=in_friend)
    if (
        deleted
        and not node.get("isImplicit")
        and (in_friend or node["name"] == "operator==")
    ):
        producer = (
            CLANG_DELETED_DEFAULTED_EQUALITY
            if node["name"] == "operator=="
            else CLANG_DELETED_DEFAULTED_HIDDEN_ORDERING
        )
        surface_facts["declared_in_headers_fact"] = Fact.present(
            True, producer=producer
        )
    return deleted


def _has_itanium_symbol(node: dict[str, Any]) -> bool:
    symbol = node.get("mangledName")
    return isinstance(symbol, str) and undecorated_symbol(node).startswith("_Z")


def generated_equality(node: dict[str, Any], *, in_friend: bool = False) -> bool:
    """Clang's implicit equality from an in-class defaulted comparison."""
    return (
        node.get("kind") == ("FunctionDecl" if in_friend else "CXXMethodDecl")
        and node.get("name") == "operator=="
        and node.get("isImplicit") is True
        and node.get("explicitlyDefaulted") in {"default", "deleted"}
        and not node.get("virtual")
        and _has_itanium_symbol(node)
    )


def collect_generated_equality(
    node: dict[str, Any],
    access: str,
    in_template: bool,
    scope: ScopePath,
    *,
    in_friend: bool,
) -> bool:
    return (
        generated_equality(node, in_friend=in_friend)
        and (in_friend or access == "public")
        and not in_template
        and bool(scope)
        and isinstance(scope[-1], Record)
        and "<" not in scope[-1].name
        and all(
            isinstance(segment, (Namespace, InlineNamespace)) for segment in scope[:-1]
        )
    )


def literal_operator(node: dict[str, Any]) -> bool:
    """``T operator""_x(...)`` at namespace scope, with a symbol of its own."""
    name = node.get("name")
    return (
        node.get("kind") == "FunctionDecl"
        and isinstance(name, str)
        and name.startswith('operator""')
        and not node.get("isImplicit")
        and _has_itanium_symbol(node)
        and not has_explicit_asm_label(node)
    )


def _deleted_declaration(node: dict[str, Any]) -> bool:
    name = node.get("name")
    if not isinstance(name, str) or not _has_itanium_symbol(node):
        return False
    if node.get("kind") == "FunctionDecl":
        return defaulted_comparison_deleted(node, in_friend=True)
    # Ordinary methods need positive evidence of an explicit deletion.
    # Special members, conversion operators and other overloaded operators
    # have separate identity or implicit-declaration rules.
    if name.isidentifier():
        return (
            node.get("kind") == "CXXMethodDecl"
            and node.get("explicitlyDeleted") is True
            and not node.get("isImplicit")
            and not node.get("virtual")
            and not has_explicit_asm_label(node)
        )
    return (
        node.get("kind") == "CXXMethodDecl"
        and name in _COMPARISONS
        and (not node.get("isImplicit") or generated_equality(node))
        and not node.get("virtual")
        and (
            node.get("explicitlyDeleted") is True or defaulted_comparison_deleted(node)
        )
    )


def _deleted_record_declarations(record: dict[str, Any]) -> Iterator[dict[str, Any]]:
    public = record["tagUsed"] == "struct"
    for decl in ast_inner(record):
        if not isinstance(decl, dict):
            continue
        kind = decl.get("kind")
        if kind == "AccessSpecDecl":
            public = decl.get("access") == "public"
        elif kind == "FriendDecl":
            # [class.friend] grants the same access from any section of the
            # class. The function itself is visible to ADL on the owner.
            yield from (
                friend
                for friend in ast_inner(decl)
                if isinstance(friend, dict)
                and friend.get("kind") == "FunctionDecl"
                and _deleted_declaration(friend)
            )
        elif kind == "CXXMethodDecl" and public and _deleted_declaration(decl):
            yield decl


def deleted_declaration_rows(root: dict[str, Any]) -> DeletedDeclarationRows:
    """Keep deleted public methods and direct hidden friends of named records."""
    rows: dict[str, tuple[list[str], str, dict[str, Any]]] = {}
    repeated: set[str] = set()

    def walk(node: dict[str, Any], scope: list[str]) -> None:
        for child in ast_inner(node):
            if not isinstance(child, dict):
                continue
            kind, name = child.get("kind"), child.get("name")
            if kind == "LinkageSpecDecl":
                walk(child, scope)
            elif literal_operator(child):
                loc = child.get("loc") or {}
                file = loc.get("file")
                if isinstance(file, str) and file:
                    rows[child["mangledName"]] = (scope, file, child)
            elif kind == "NamespaceDecl" and isinstance(name, str) and name:
                walk(child, [*scope, name])
            elif (
                kind == "CXXRecordDecl"
                and child.get("completeDefinition")
                and isinstance(name, str)
                and name
                and child.get("tagUsed") in {"class", "struct"}
            ):
                for declaration in _deleted_record_declarations(child):
                    loc = declaration.get("loc") or {}
                    file = loc.get("file")
                    if not isinstance(file, str) or not file:
                        continue
                    symbol = declaration["mangledName"]
                    if symbol in rows:
                        repeated.add(symbol)
                    rows[symbol] = ([*scope, name], file, declaration)

    walk(root, [])
    return [row for symbol, row in rows.items() if symbol not in repeated]


def decode_deleted_declaration_rows(value: Any) -> DeletedDeclarationRows | None:
    if not isinstance(value, list):
        return None
    rows: DeletedDeclarationRows = []
    symbols: set[str] = set()
    for row in value:
        if not isinstance(row, list) or len(row) != 3:
            return None
        scope, file, method = row
        if (
            not isinstance(scope, list)
            or not isinstance(method, dict)
            or not (scope or literal_operator(method))
            or not all(isinstance(part, str) and part for part in scope)
            or not isinstance(file, str)
            or not file
            or not (_deleted_declaration(method) or literal_operator(method))
            or not isinstance(method.get("loc"), dict)
            or method["loc"].get("file") != file
            or method["mangledName"] in symbols
        ):
            return None
        symbols.add(method["mangledName"])
        rows.append((scope, file, method))
    return rows
