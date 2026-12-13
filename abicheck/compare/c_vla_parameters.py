# SPDX-License-Identifier: Apache-2.0
"""Recognize equivalent simple C variable array bounds in parameter types."""

from __future__ import annotations

import ast
import re
from dataclasses import replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..model.declarations import Function
    from .function_signature import FunctionSignature

# Clang preserves the grouped pointer. CastXML places the pointer after the array.
_ELEMENT = r"(?P<element>[^()\[\]*&]+?)"
_POINTER = r"(?P<pointer>(?:\*\s*)+)"
_BOUNDS = r"(?P<bounds>(?:\s*\[[^\[\]]+\])+)"
_GROUPED = re.compile(_ELEMENT + r"\s*\(\s*" + _POINTER + r"\)\s*" + _BOUNDS)
_POSTFIX = re.compile(_ELEMENT + _BOUNDS + r"\s*" + _POINTER)
_DIMENSION = re.compile(r"\[([^\[\]]+)\]")
_SIMPLE_C_EXPRESSION = re.compile(r"[a-zA-Z0-9_()+*\- /%\t]+")
_BINARY_OPERATORS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod)
_UNARY_OPERATORS = (ast.UAdd, ast.USub)


def _expression_key(
    node: ast.AST, names: dict[str, int], text: str
) -> tuple[object, ...] | None:
    if isinstance(node, ast.Name) and node.id in names:
        return ("parameter", names[node.id])
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return ("integer", text[node.col_offset : node.end_col_offset])
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, _UNARY_OPERATORS):
        inner = _expression_key(node.operand, names, text)
        return None if inner is None else (type(node.op).__name__, inner)
    if isinstance(node, ast.BinOp) and isinstance(node.op, _BINARY_OPERATORS):
        left = _expression_key(node.left, names, text)
        right = _expression_key(node.right, names, text)
        if left is not None and right is not None:
            return (type(node.op).__name__, left, right)
    return None


def _bound_expression(text: str, names: dict[str, int]) -> tuple[object, ...] | None:
    text = text.strip()
    if not _SIMPLE_C_EXPRESSION.fullmatch(text) or any(
        token in text for token in ("++", "--", "//", "/*", "**")
    ):
        return None
    try:
        # Only the structure is used. No arithmetic evaluation or rewriting
        # that could change C's signedness, overflow or evaluation rules.
        return _expression_key(ast.parse(text, mode="eval").body, names, text)
    except (SyntaxError, RecursionError, ValueError):
        return None


def _parameter_key(spelling: str, names: dict[str, int]) -> tuple[object, ...] | None:
    match = _GROUPED.fullmatch(spelling.strip()) or _POSTFIX.fullmatch(spelling.strip())
    if match is None:
        return None
    bounds = tuple(
        _bound_expression(dimension, names)
        for dimension in _DIMENSION.findall(match["bounds"])
    )
    if None in bounds:
        return None
    return (" ".join(match["element"].split()), match["pointer"].count("*"), bounds)


def with_equivalent_c_vla_parameters(
    old: FunctionSignature,
    new: FunctionSignature,
    before: Function,
    after: Function,
) -> FunctionSignature:
    if old.param_types is None or new.param_types is None:
        return new
    params = list(new.param_types)
    old_scope: dict[str, int] = {}
    new_scope: dict[str, int] = {}
    for index, (left, right, old_param, new_param) in enumerate(
        zip(old.param_types, new.param_types, before.params, after.params)
    ):
        if left != right and "[" in left and "[" in right:
            key = _parameter_key(left, old_scope)
            if key is not None and key == _parameter_key(right, new_scope):
                params[index] = left
        # A declaration can use an earlier parameter or an outer identifier.
        # A name from a later parameter is not yet in prototype scope.
        if old_param.name:
            old_scope[old_param.name] = index
        if new_param.name:
            new_scope[new_param.name] = index
    return (
        replace(new, param_types=tuple(params))
        if tuple(params) != new.param_types
        else new
    )
