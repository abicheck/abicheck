# SPDX-License-Identifier: Apache-2.0
"""Read the call-operator category of a direct namespace lambda alias."""

from __future__ import annotations

from typing import Any

from ....model.lambda_call_kinds import LambdaCallKind
from .ast_inner import ast_inner

LambdaAliasRows = dict[str, tuple[str, str]]
_KINDS = frozenset(LambdaCallKind)
_TEMPLATE_PARAMETERS = frozenset(
    {"TemplateTypeParmDecl", "NonTypeTemplateParmDecl", "TemplateTemplateParmDecl"}
)


def _children(node: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    return [
        child
        for child in ast_inner(node)
        if isinstance(child, dict) and child.get("kind") == kind
    ]


def primary_lambda_call_operator(
    record: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Return the unique call template and its primary method, excluding instantiations."""
    templates = [
        child
        for child in _children(record, "FunctionTemplateDecl")
        if child.get("name") == "operator()" and not child.get("isImplicit")
    ]
    if len(templates) != 1:
        return None
    template = templates[0]
    patterns = [
        method
        for method in _children(template, "CXXMethodDecl")
        if method.get("name") == "operator()"
        and not _children(method, "TemplateArgument")
    ]
    if len(patterns) != 1:
        return None
    return template, patterns[0]


def _deduced_object_kind(record: dict[str, Any]) -> LambdaCallKind | None:
    """Classify the primary call template's deduced object type parameter."""
    primary = primary_lambda_call_operator(record)
    if primary is None:
        return None
    template, method = primary
    parameters = [
        child
        for child in ast_inner(template)
        if isinstance(child, dict) and child.get("kind") in _TEMPLATE_PARAMETERS
    ]
    if len(parameters) != 1:
        return None
    template_parameter = parameters[0]
    if template_parameter.get(
        "kind"
    ) != "TemplateTypeParmDecl" or template_parameter.get("isParameterPack"):
        return None
    params = _children(method, "ParmVarDecl")
    if not params or not params[0].get("explicitObjectParameter"):
        return None
    receiver = (
        "auto"
        if template_parameter.get("isImplicit")
        else template_parameter.get("name")
    )
    spelling = (params[0].get("type") or {}).get("qualType")
    if not isinstance(receiver, str) or not receiver or not isinstance(spelling, str):
        return None
    return deduced_receiver_kind(receiver, spelling)


def deduced_receiver_kind(receiver: str, spelling: str) -> LambdaCallKind | None:
    """Classify the cv/ref spelling of the explicit object template parameter."""
    spelling = spelling.strip()
    if spelling.endswith("&&"):
        reference = "&&"
    elif spelling.endswith("&"):
        reference = "&"
    else:
        reference = ""
    parts = spelling.removesuffix(reference).split()
    if parts and parts[-1] == receiver:
        qualifiers = parts[:-1]
    elif parts and parts[0] == receiver:
        qualifiers = parts[1:]
    else:
        return None
    match qualifiers:
        case []:
            lvalue = LambdaCallKind.LVALUE_EXPLICIT_OBJECT
            rvalue = LambdaCallKind.DEDUCED_EXPLICIT_OBJECT
        case ["const"]:
            lvalue = LambdaCallKind.CONST_LVALUE_EXPLICIT_OBJECT
            rvalue = LambdaCallKind.CONST_RVALUE_EXPLICIT_OBJECT
        case ["volatile"]:
            lvalue = LambdaCallKind.VOLATILE_LVALUE_EXPLICIT_OBJECT
            rvalue = LambdaCallKind.VOLATILE_RVALUE_EXPLICIT_OBJECT
        case ["const", "volatile"] | ["volatile", "const"]:
            lvalue = LambdaCallKind.CONST_VOLATILE_LVALUE_EXPLICIT_OBJECT
            rvalue = LambdaCallKind.CONST_VOLATILE_RVALUE_EXPLICIT_OBJECT
        case _:
            return None
    if not reference:
        # Top-level cv is dropped from the function parameter type.
        return LambdaCallKind.VALUE_EXPLICIT_OBJECT
    return rvalue if reference == "&&" else lvalue


def direct_lambda_record(alias: dict[str, Any]) -> dict[str, Any] | None:
    """Return the closure record for a direct `decltype(lambda)` alias."""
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
    return records[0]


def _call_operator_kind(alias: dict[str, Any]) -> LambdaCallKind | None:
    record = direct_lambda_record(alias)
    if record is None:
        return None
    methods = [
        method
        for method in _children(record, "CXXMethodDecl")
        if method.get("name") == "operator()" and not method.get("isImplicit")
    ]
    if not methods:
        return _deduced_object_kind(record)
    if len(methods) != 1:
        return None
    method = methods[0]
    if method.get("storageClass") == "static":
        return LambdaCallKind.STATIC
    if any(p.get("explicitObjectParameter") for p in _children(method, "ParmVarDecl")):
        return LambdaCallKind.EXPLICIT_OBJECT
    return LambdaCallKind.MEMBER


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
                call_kind = _call_operator_kind(child)
                if isinstance(file, str) and file and call_kind is not None:
                    rows[key] = (file, call_kind)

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
            or not isinstance(row[1], str)
            or row[1] not in _KINDS
        ):
            return None
        result[name] = (row[0], row[1])
    return result
