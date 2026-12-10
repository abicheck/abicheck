# SPDX-License-Identifier: Apache-2.0
"""Clang's grouped arguments and direct scalar packs in partial specializations."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .ast_inner import ast_inner


def unspelled_template_pack(argument: dict[str, Any]) -> bool:
    return argument.get("isPack") is True and ast_inner(argument) == [
        {"kind": "TemplateArgument"}
    ]


def partial_argument_items(
    argument: dict[str, Any],
) -> tuple[dict[str, Any], ...] | None:
    """Keep scalar and template packs in one slot and flatten ordinary type packs."""
    if not argument.get("isPack") or unspelled_template_pack(argument):
        return (argument,)
    elements = ast_inner(argument)
    if any(
        not isinstance(element, dict)
        or element.get("kind") != "TemplateArgument"
        or element.get("isPack")
        for element in elements
    ):
        return None
    if elements and all(element.get("isExpr") for element in elements):
        return (argument,)
    if any(not (element.get("type") or {}).get("qualType") for element in elements):
        return None
    return tuple(elements)


def direct_scalar_pack(
    argument: dict[str, Any],
    written: tuple[str, ...],
    resolve: Callable[[dict[str, Any], str], tuple[str, str] | None],
) -> tuple[str, set[str]] | None:
    elements = ast_inner(argument)
    if not elements or len(elements) != len(written):
        return None
    values = []
    used = set()
    for element, phrase in zip(elements, written, strict=True):
        if not isinstance(element, dict) or not element.get("isExpr"):
            return None
        if (found := resolve(element, phrase)) is None:
            return None
        text, key = found
        values.append(text)
        used.add(key)
    return ", ".join(values), used


def confirmed_decimal(argument: dict[str, Any], written: str, canonical: str) -> bool:
    """Accept only the same non-negative decimal in the source and Clang AST."""
    value = argument.get("value")
    return type(value) is int and value >= 0 and str(value) == written == canonical


def type_pack_pattern(argument: dict[str, Any]) -> dict[str, Any] | None:
    nodes = ast_inner(argument)
    if len(nodes) != 1 or not isinstance(expansion := nodes[0], dict):
        return None
    if expansion.get("kind") != "PackExpansionType":
        return None
    children = ast_inner(expansion)
    if len(children) != 1 or not isinstance(pattern := children[0], dict):
        return None
    return {"type": pattern.get("type"), "inner": [pattern]}
