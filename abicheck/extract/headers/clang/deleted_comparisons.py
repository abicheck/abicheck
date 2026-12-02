# SPDX-License-Identifier: Apache-2.0
"""Public comparison declarations that CastXML omits after C++ deletion."""

from __future__ import annotations

from typing import Any

from ....model.identity import InlineNamespace, Namespace, Record, ScopePath
from .ast_inner import ast_inner

DeletedComparisonRows = list[tuple[list[str], str, dict[str, Any]]]
_COMPARISONS = {"operator<=>", "operator=="}


def defaulted_comparison_deleted(node: dict[str, Any]) -> bool:
    return (
        node.get("kind") == "CXXMethodDecl"
        and (node.get("name") == "operator<=>" or generated_equality(node))
        and node.get("explicitlyDefaulted") == "deleted"
    )


def _has_itanium_symbol(node: dict[str, Any]) -> bool:
    symbol = node.get("mangledName")
    return isinstance(symbol, str) and symbol.startswith("_Z")


def generated_equality(node: dict[str, Any]) -> bool:
    """Clang's implicit member equality from an in-class defaulted comparison."""
    return (
        node.get("kind") == "CXXMethodDecl"
        and node.get("name") == "operator=="
        and node.get("isImplicit") is True
        and node.get("explicitlyDefaulted") in {"default", "deleted"}
        and not node.get("virtual")
        and _has_itanium_symbol(node)
    )


def collect_generated_equality(
    node: dict[str, Any], access: str, in_template: bool, scope: ScopePath
) -> bool:
    return (
        generated_equality(node)
        and access == "public"
        and not in_template
        and bool(scope)
        and isinstance(scope[-1], Record)
        and "<" not in scope[-1].name
        and all(
            isinstance(segment, (Namespace, InlineNamespace)) for segment in scope[:-1]
        )
    )


def _deleted_comparison(node: dict[str, Any]) -> bool:
    return (
        node.get("kind") == "CXXMethodDecl"
        and node.get("name") in _COMPARISONS
        and (not node.get("isImplicit") or generated_equality(node))
        and not node.get("virtual")
        and (
            node.get("explicitlyDeleted") is True or defaulted_comparison_deleted(node)
        )
        and _has_itanium_symbol(node)
    )


def deleted_comparison_rows(root: dict[str, Any]) -> DeletedComparisonRows:
    """Keep deleted, public, direct methods of named namespace-scope records."""
    rows: dict[str, tuple[list[str], str, dict[str, Any]]] = {}
    repeated: set[str] = set()

    def walk(node: dict[str, Any], scope: list[str]) -> None:
        for child in ast_inner(node):
            if not isinstance(child, dict):
                continue
            kind, name = child.get("kind"), child.get("name")
            if kind == "LinkageSpecDecl":
                walk(child, scope)
            elif kind == "NamespaceDecl" and isinstance(name, str) and name:
                walk(child, [*scope, name])
            elif (
                kind == "CXXRecordDecl"
                and child.get("completeDefinition")
                and isinstance(name, str)
                and name
                and child.get("tagUsed") in {"class", "struct"}
            ):
                public = child["tagUsed"] == "struct"
                for method in ast_inner(child):
                    if not isinstance(method, dict):
                        continue
                    if method.get("kind") == "AccessSpecDecl":
                        public = method.get("access") == "public"
                    elif public and _deleted_comparison(method):
                        loc = method.get("loc") or {}
                        file = loc.get("file")
                        if not isinstance(file, str) or not file:
                            continue
                        symbol = method["mangledName"]
                        if symbol in rows:
                            repeated.add(symbol)
                        rows[symbol] = ([*scope, name], file, method)

    walk(root, [])
    return [row for symbol, row in rows.items() if symbol not in repeated]


def decode_deleted_comparison_rows(value: Any) -> DeletedComparisonRows | None:
    if not isinstance(value, list):
        return None
    rows: DeletedComparisonRows = []
    for row in value:
        if not isinstance(row, list) or len(row) != 3:
            return None
        scope, file, method = row
        if (
            not isinstance(scope, list)
            or not scope
            or not all(isinstance(part, str) and part for part in scope)
            or not isinstance(file, str)
            or not file
            or not isinstance(method, dict)
            or not _deleted_comparison(method)
        ):
            return None
        rows.append((scope, file, method))
    return rows
