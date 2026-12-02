# SPDX-License-Identifier: Apache-2.0
"""Compiler-confirmed declaration order for direct aggregate designators."""

from __future__ import annotations

from typing import Any

from .ast_inner import ast_inner


def designator_order(node: dict[str, Any]) -> tuple[str, ...] | None:
    data = node.get("definitionData")
    if (
        node.get("kind") != "CXXRecordDecl"
        or node.get("tagUsed") not in {"class", "struct"}
        or not node.get("completeDefinition")
        or node.get("bases")
        or not isinstance(data, dict)
        or data.get("isAggregate") is not True
        or data.get("hasUserDeclaredConstructor")
    ):
        return None
    names: list[str] = []
    for child in ast_inner(node):
        if isinstance(child, dict) and child.get("kind") == "FieldDecl":
            name = child.get("name")
            if not isinstance(name, str) or not name or child.get("isBitfield"):
                return None
            names.append(name)
    return tuple(names) if len(names) >= 2 else None


def designator_orders(root: dict[str, Any]) -> dict[str, list[str]]:
    """Qualified names of unambiguous namespace-scope aggregate definitions."""
    orders: dict[str, list[str]] = {}
    seen: set[str] = set()
    repeated: set[str] = set()

    def walk(node: dict[str, Any], path: tuple[str, ...]) -> None:
        for child in ast_inner(node):
            if not isinstance(child, dict):
                continue
            kind, name = child.get("kind"), child.get("name")
            if kind == "LinkageSpecDecl":
                walk(child, path)
            elif isinstance(name, str) and name:
                if kind == "NamespaceDecl":
                    walk(child, (*path, name))
                elif kind == "CXXRecordDecl" and child.get("completeDefinition"):
                    key = "::".join((*path, name))
                    if key in seen:
                        repeated.add(key)
                    seen.add(key)
                    if (order := designator_order(child)) is not None:
                        orders[key] = list(order)

    walk(root, ())
    return {name: order for name, order in orders.items() if name not in repeated}
