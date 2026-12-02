# SPDX-License-Identifier: Apache-2.0
"""Read the call-operator category of a direct namespace lambda alias."""

from __future__ import annotations

from typing import Any

from .ast_inner import ast_inner

LambdaAliasRows = dict[str, tuple[str, bool]]


def _children(node: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    return [
        child
        for child in ast_inner(node)
        if isinstance(child, dict) and child.get("kind") == kind
    ]


def _static_call_operator(alias: dict[str, Any]) -> bool | None:
    types = _children(alias, "DecltypeType")
    if len(types) != 1:
        return None
    children = ast_inner(types[0])
    expr = children[0] if children else None
    while isinstance(expr, dict) and expr.get("kind") in {
        "ParenExpr",
        "CXXBindTemporaryExpr",
    }:
        parts = ast_inner(expr)
        expr = parts[0] if len(parts) == 1 else None
    if not isinstance(expr, dict) or expr.get("kind") != "LambdaExpr":
        return None
    records = _children(expr, "CXXRecordDecl")
    if (
        len(records) != 1
        or (records[0].get("definitionData") or {}).get("isLambda") is not True
    ):
        return None
    methods = [
        method
        for method in _children(records[0], "CXXMethodDecl")
        if method.get("name") == "operator()" and not method.get("isImplicit")
    ]
    if len(methods) != 1 or any(
        p.get("explicitObjectParameter") for p in _children(methods[0], "ParmVarDecl")
    ):
        return None
    return methods[0].get("storageClass") == "static"


def lambda_alias_rows(root: dict[str, Any]) -> LambdaAliasRows:
    """Only named, namespace-scope aliases with an immediate lambda operand."""
    rows: LambdaAliasRows = {}
    repeated: set[str] = set()

    def walk(node: dict[str, Any], scope: tuple[str, ...]) -> None:
        for child in ast_inner(node):
            if not isinstance(child, dict):
                continue
            kind, name = child.get("kind"), child.get("name")
            if kind == "LinkageSpecDecl":
                walk(child, scope)
            elif kind == "NamespaceDecl" and isinstance(name, str) and name:
                walk(child, (*scope, name))
            elif kind == "TypeAliasDecl" and isinstance(name, str) and name:
                key = "::".join((*scope, name))
                if key in rows:
                    repeated.add(key)
                file = (child.get("loc") or {}).get("file")
                static = _static_call_operator(child)
                if isinstance(file, str) and file and static is not None:
                    rows[key] = (file, static)

    walk(root, ())
    return {name: row for name, row in rows.items() if name not in repeated}


def decode_lambda_alias_rows(raw: Any) -> LambdaAliasRows | None:
    if not isinstance(raw, dict):
        return None
    result: LambdaAliasRows = {}
    for name, row in raw.items():
        if (
            not isinstance(name, str)
            or not isinstance(row, list)
            or len(row) != 2
            or not isinstance(row[0], str)
            or type(row[1]) is not bool
        ):
            return None
        result[name] = (row[0], row[1])
    return result
