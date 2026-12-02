# SPDX-License-Identifier: Apache-2.0
"""Fold direct consteval pack projections from compiler-resolved AST facts."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from .ast_inner import ast_inner

Node = dict[str, Any]
_SCOPES = frozenset({"TranslationUnitDecl", "LinkageSpecDecl", "ExportDecl"})


def _named_declarations(node: Node, scope: str = "") -> Iterator[tuple[str, Node]]:
    """Walk namespace-scope declarations without descending into bodies."""
    kind = node.get("kind")
    name = node.get("name")
    if kind == "NamespaceDecl" and isinstance(name, str) and name:
        scope += name + "::"
    elif kind not in _SCOPES:
        if kind in {"FunctionTemplateDecl", "VarDecl"} and isinstance(name, str):
            yield scope + name, node
        return
    for child in ast_inner(node):
        if isinstance(child, dict):
            yield from _named_declarations(child, scope)


def _children(node: Node, kind: str) -> list[Node]:
    return [
        item
        for item in ast_inner(node)
        if isinstance(item, dict) and item.get("kind") == kind
    ]


def _only_child(node: Node, kind: str) -> Node:
    inner = ast_inner(node)
    if len(inner) == 1 and isinstance(inner[0], dict) and inner[0].get("kind") == kind:
        return inner[0]
    return {}


def _type(node: Node) -> str:
    qual = node.get("type")
    return str(qual.get("qualType", "")) if isinstance(qual, dict) else ""


def _refers_to(expr: Node, kind: str) -> str | None:
    ref = expr.get("referencedDecl")
    if isinstance(ref, dict) and ref.get("kind") == kind:
        identity = ref.get("id")
        return identity if isinstance(identity, str) and identity else None
    return None


def _indexed_parameter(special: Node, pack_id: str, count: int) -> int | None:
    bodies = _children(special, "CompoundStmt")
    if len(bodies) != 1:
        return None
    returned = _only_child(bodies[0], "ReturnStmt")
    conversion = _only_child(returned, "ImplicitCastExpr")
    if conversion.get("castKind") != "LValueToRValue" or _type(conversion) != "int":
        return None
    indexed = _only_child(conversion, "PackIndexingExpr")
    inner = ast_inner(indexed)
    if (
        _type(indexed) != "int"
        or len(inner) != 2
        or not all(isinstance(c, dict) for c in inner)
    ):
        return None
    reference, index = inner
    if (
        reference.get("kind") != "DeclRefExpr"
        or _refers_to(reference, "ParmVarDecl") != pack_id
        or index.get("kind") != "ConstantExpr"
    ):
        return None
    number = index.get("value")
    # The compiler supplies the evaluated size_t index. Validate it against
    # the specialization's parameter count before converting it.
    if (
        isinstance(number, str)
        and len(number) <= len(str(count))
        and number.isascii()
        and number.isdecimal()
        and (value := int(number)) < count
    ):
        return value
    return None


def _specializations(template: Node) -> Iterator[tuple[str, tuple[int, int]]]:
    decls = _children(template, "FunctionDecl")
    patterns = [decl for decl in decls if not decl.get("mangledName")]
    if len(patterns) != 1 or patterns[0].get("immediate") is not True:
        return
    pack = _children(patterns[0], "ParmVarDecl")
    if len(pack) != 1 or pack[0].get("isParameterPack") is not True:
        return
    pack_id = pack[0].get("id")
    if not isinstance(pack_id, str) or not pack_id:
        return
    for special in decls:
        identity = special.get("id")
        if (
            not special.get("mangledName")
            or special.get("immediate") is not True
            or not isinstance(identity, str)
        ):
            continue
        params = _children(special, "ParmVarDecl")
        if params and all(_type(p) == "int" for p in params):
            index = _indexed_parameter(special, pack_id, len(params))
            if index is not None:
                yield identity, (index, len(params))


def _call_value(node: Node, projections: dict[str, tuple[int, int]]) -> str | None:
    if node.get("constexpr") is not True or _type(node) != "const int":
        return None
    wrapped = _children(node, "ConstantExpr")
    if len(wrapped) != 1:
        return None
    call = _only_child(wrapped[0], "CallExpr")
    parts = ast_inner(call)
    if not parts or not all(isinstance(child, dict) for child in parts):
        return None
    callee, *args = parts
    if (
        callee.get("kind") != "ImplicitCastExpr"
        or callee.get("castKind") != "FunctionToPointerDecay"
    ):
        return None
    identity = _refers_to(_only_child(callee, "DeclRefExpr"), "FunctionDecl")
    projection = projections.get(identity) if identity else None
    if projection is None or len(args) != projection[1]:
        return None
    if not all(
        arg.get("kind") == "IntegerLiteral" and _type(arg) == "int" for arg in args
    ):
        return None
    value = args[projection[0]].get("value")
    return (
        value
        if isinstance(value, str) and value.isascii() and value.isdecimal()
        else None
    )


def pack_index_constant_values(root: Node) -> dict[str, str]:
    """A direct int-literal call to a consteval function that returns its pack element.

    The compiler resolves the call, constexpr index, argument types and
    literals. This reader handles only the body of a direct selection, so it
    cannot fold a conversion, computation or unrelated same-named overload.
    """
    projections = dict(
        entry
        for _, decl in _named_declarations(root)
        if decl.get("kind") == "FunctionTemplateDecl"
        for entry in _specializations(decl)
    )
    if not projections:
        return {}
    values: dict[str, str] = {}
    seen: set[str] = set()
    for name, node in _named_declarations(root):
        if node.get("kind") != "VarDecl":
            continue
        if name in seen:
            values.pop(name, None)
        elif (value := _call_value(node, projections)) is not None:
            values[name] = value
        seen.add(name)
    return values
