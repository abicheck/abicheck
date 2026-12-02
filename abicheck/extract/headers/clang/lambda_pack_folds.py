# SPDX-License-Identifier: Apache-2.0
"""Recover the operator of an explicit-object lambda's unary concept fold."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .ast_inner import ast_inner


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


def _unary_operator(
    fold: dict[str, Any],
    operand: dict[str, Any],
    header: str,
    read: Callable[[str, int, int], str | None],
) -> str | None:
    bounds, inside = _span(fold, header), _span(operand, header)
    if bounds is None or inside is None:
        return None
    start, stop = bounds
    first, last = inside
    if not start < first < last < stop:
        return None
    before = read(header, start, first)
    after = read(header, last, stop)
    if before is None or after is None:
        return None
    left, right = "".join(before.split()), "".join(after.split())
    for operator in ("&&", "||"):
        if (left, right) in {("(", f"{operator}...)"), (f"(...{operator}", ")")}:
            return operator
    return None


def normalize_pack_folds(
    node: dict[str, Any],
    header: str,
    read: Callable[[str, int, int], str | None],
    concept_name: Callable[[dict[str, Any]], str],
    *,
    implicit: bool = False,
) -> dict[str, Any] | None:
    """Canonicalize unary logical concept folds, or fail closed on unknown folds.

    Clang 19 omits the fold operator from JSON. The gaps around the compiler's
    operand span must spell the entire unary fold syntax. A fold synthesized
    for a constrained type parameter pack is a conjunction by construction.
    """
    kind = node.get("kind")
    if kind == "FoldExpandedConstraint" or (implicit and kind != "CXXFoldExpr"):
        return None
    if kind == "CXXFoldExpr":
        operands = [
            child for child in ast_inner(node) if isinstance(child, dict) and child
        ]
        if len(operands) != 1 or operands[0].get("kind") != "ConceptSpecializationExpr":
            return None
        concepts = [
            child
            for child in ast_inner(operands[0])
            if isinstance(child, dict)
            and child.get("kind") == "ImplicitConceptSpecializationDecl"
        ]
        if len(concepts) != 1 or concept_name(concepts[0]) == "?":
            return None
        operand = normalize_pack_folds(operands[0], header, read, concept_name)
        if operand is None:
            return None
        operator = (
            "&&" if implicit else _unary_operator(node, operands[0], header, read)
        )
        if operator is None:
            return None
        return {"kind": "CXXFoldExpr", "opcode": operator, "inner": [operand]}

    children = []
    for child in ast_inner(node):
        if isinstance(child, dict):
            child = normalize_pack_folds(child, header, read, concept_name)
            if child is None:
                return None
        children.append(child)
    return {**node, "inner": children} if children else node
