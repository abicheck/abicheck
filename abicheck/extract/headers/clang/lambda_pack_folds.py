# SPDX-License-Identifier: Apache-2.0
"""Recover the operator of a logical concept fold from its source spans."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from .ast_inner import ast_inner

_FOLD_TOKEN = re.compile(r"&&|\|\||\.\.\.|[A-Za-z_][A-Za-z_0-9]*|\S")
_ALTERNATIVE_OPERATOR = {"and": "&&", "or": "||"}


def _fold_tokens(text: str) -> list[str]:
    return [_ALTERNATIVE_OPERATOR.get(t, t) for t in _FOLD_TOKEN.findall(text)]


def _span(node: dict[str, Any], header: str) -> tuple[int, int] | None:
    span = node.get("range")
    if not isinstance(span, dict):
        return None
    begin, end = span.get("begin"), span.get("end")
    if not isinstance(begin, dict) or not isinstance(end, dict):
        return None
    for location in (begin, end):
        if {"expansionLoc", "spellingLoc"} & location.keys() or location.get(
            "file", header
        ) != header:
            return None
    start, stop, width = begin.get("offset"), end.get("offset"), end.get("tokLen")
    if (
        not isinstance(start, int)
        or not isinstance(stop, int)
        or not isinstance(width, int)
    ):
        return None
    if start < 0 or stop < start or width < 1:
        return None
    return start, stop + width


def _operator(
    fold: dict[str, Any],
    operands: list[dict[str, Any]],
    header: str,
    read: Callable[[str, int, int], str | None],
) -> str | None:
    bounds = _span(fold, header)
    if bounds is None:
        return None
    cursor, stop = bounds
    gaps = []
    for operand in operands:
        inside = _span(operand, header)
        if inside is None:
            return None
        start, end = inside
        if not cursor < start < end < stop:
            return None
        gap = read(header, cursor, start)
        if gap is None:
            return None
        gaps.append(_fold_tokens(gap))
        cursor = end
    tail = read(header, cursor, stop)
    if tail is None:
        return None
    gaps.append(_fold_tokens(tail))
    for operator in ("&&", "||"):
        if gaps in (
            [["("], [operator, "...", ")"]],
            [["(", "...", operator], [")"]],
            [["("], [operator, "...", operator], [")"]],
        ):
            return operator
    return None


def _without_parens(node: dict[str, Any]) -> dict[str, Any] | None:
    while node.get("kind") == "ParenExpr":
        children = ast_inner(node)
        if len(children) != 1 or not isinstance(children[0], dict):
            return None
        node = children[0]
    return node


def _boolean_initializer(node: dict[str, Any]) -> bool:
    """The supported initializer is a literal or a bool template value, optionally negated."""
    initializer = _without_parens(node)
    if initializer is None or (initializer.get("type") or {}).get("qualType") != "bool":
        return False
    if initializer.get("kind") == "UnaryOperator" and initializer.get("opcode") == "!":
        children = ast_inner(initializer)
        if len(children) != 1 or not isinstance(children[0], dict):
            return False
        initializer = _without_parens(children[0])
        if initializer is None:
            return False
    if initializer.get("kind") == "CXXBoolLiteralExpr":
        return isinstance(initializer.get("value"), bool)
    declaration = initializer.get("referencedDecl")
    return (
        initializer.get("kind") == "DeclRefExpr"
        and isinstance(declaration, dict)
        and declaration.get("kind") == "NonTypeTemplateParmDecl"
        and (declaration.get("type") or {}).get("qualType") == "bool"
    )


def _concept_operand(
    node: dict[str, Any], concept_name: Callable[[dict[str, Any]], str]
) -> bool:
    operand = _without_parens(node)
    if operand is None:
        return False
    kind = operand.get("kind")
    children = ast_inner(operand)
    if kind == "BinaryOperator" and operand.get("opcode") in {"&&", "||"}:
        return len(children) == 2 and all(
            isinstance(child, dict) and _concept_operand(child, concept_name)
            for child in children
        )
    if kind != "ConceptSpecializationExpr":
        return False
    concepts = [
        child
        for child in children
        if isinstance(child, dict)
        and child.get("kind") == "ImplicitConceptSpecializationDecl"
    ]
    return len(concepts) == 1 and concept_name(concepts[0]) != "?"


def normalize_pack_folds(
    node: dict[str, Any],
    header: str,
    read: Callable[[str, int, int], str | None],
    concept_name: Callable[[dict[str, Any]], str],
    *,
    implicit: bool = False,
) -> dict[str, Any] | None:
    """Canonicalize supported logical concept folds using their source gaps.

    Clang 19 omits the fold operator from JSON. The gaps around the compiler's
    operand spans must spell the entire unary or binary fold syntax. A fold synthesized
    for a constrained type parameter pack is a conjunction by construction.
    """
    kind = node.get("kind")
    if kind == "FoldExpandedConstraint" or (implicit and kind != "CXXFoldExpr"):
        return None
    if kind == "CXXFoldExpr":
        operands = [
            child for child in ast_inner(node) if isinstance(child, dict) and child
        ]
        concept_operands = [c for c in operands if _concept_operand(c, concept_name)]
        if len(concept_operands) != 1:
            return None
        if len(operands) == 2 and not implicit:
            initializer = next(c for c in operands if c is not concept_operands[0])
            if not _boolean_initializer(initializer):
                return None
        elif len(operands) != 1:
            return None
        operator = "&&" if implicit else _operator(node, operands, header, read)
        if operator is None:
            return None
        normalized = []
        for operand in operands:
            clean = normalize_pack_folds(operand, header, read, concept_name)
            if clean is None:
                return None
            normalized.append(clean)
        # Binary folds preserve operand order (including initializer placement).
        return {"kind": "CXXFoldExpr", "opcode": operator, "inner": normalized}

    children = []
    for child in ast_inner(node):
        if isinstance(child, dict):
            child = normalize_pack_folds(child, header, read, concept_name)
            if child is None:
                return None
        children.append(child)
    return {**node, "inner": children} if children else node
