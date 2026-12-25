# SPDX-License-Identifier: Apache-2.0
"""Literal operators (``operator""_x``), which CastXML leaves out of its XML.

The rows have the form of the deleted-declaration rows, which CastXML's parser
replays through the clang function parser.
"""

from __future__ import annotations

from typing import Any

from .ast_inner import ast_inner
from .context import has_explicit_asm_label, node_file

__all__ = ["is_literal_operator", "literal_operator_rows"]

_PREFIX = 'operator""'
_SCOPES = {"NamespaceDecl", "LinkageSpecDecl"}
#: The standard library's own suffixes, which no compared library declares.
_FOREIGN = {"std", "__gnu_cxx"}


def is_literal_operator(node: dict[str, Any]) -> bool:
    symbol = node.get("mangledName")
    return (
        node.get("kind") == "FunctionDecl"
        and str(node.get("name") or "").startswith(_PREFIX)
        and isinstance(symbol, str)
        and symbol.startswith("_Z")
        and not node.get("isImplicit")
        and not has_explicit_asm_label(node)
    )


def _signature(node: dict[str, Any], file: str) -> dict[str, Any]:
    """*node* without its body, and with the file clang left implicit."""
    kept = [
        child
        for child in ast_inner(node)
        if isinstance(child, dict)
        and str(child.get("kind")).endswith(("Attr", "ParmVarDecl"))
    ]
    return {
        **{key: value for key, value in node.items() if key != "inner"},
        "loc": {**(node.get("loc") or {}), "file": file},
        "inner": kept,
    }


def _present(node: dict[str, Any]) -> bool:
    return any(
        is_literal_operator(child)
        or (
            child.get("kind") in _SCOPES
            and child.get("name") not in _FOREIGN
            and _present(child)
        )
        for child in ast_inner(node)
        if isinstance(child, dict)
    )


def _last_file(node: dict[str, Any], file: str) -> str:
    for child in ast_inner(node):
        if isinstance(child, dict):
            file = _last_file(child, node_file(child, file))
    return file


def literal_operator_rows(
    root: dict[str, Any],
) -> list[tuple[list[str], str, dict[str, Any]]]:
    """``(scope, file, declaration)`` of each non-template literal operator.

    The scope leaves out inline namespaces, as CastXML does; the mangled name
    keeps them.
    """
    if not _present(root):
        return []
    rows: dict[str, tuple[list[str], str, dict[str, Any]]] = {}

    def walk(node: dict[str, Any], scope: list[str], file: str) -> str:
        for child in ast_inner(node):
            if not isinstance(child, dict):
                continue
            file = node_file(child, file)
            kind, name = child.get("kind"), child.get("name")
            if kind == "LinkageSpecDecl":
                file = walk(child, scope, file)
                continue
            if kind == "NamespaceDecl" and name and name not in _FOREIGN:
                inner = scope if child.get("isInline") else [*scope, str(name)]
                file = walk(child, inner, file)
                continue
            if is_literal_operator(child) and file:
                # A redeclaration repeats the first one.
                rows.setdefault(
                    child["mangledName"], (scope, file, _signature(child, file))
                )
            file = _last_file(child, file)
        return file

    walk(root, [], "")
    return list(rows.values())
