# SPDX-License-Identifier: Apache-2.0
"""The parts of a Clang declaration that run without a written call."""

from __future__ import annotations

from typing import Any

from .ast_inner import ast_inner

__all__ = ["destructor_subobjects", "initializer_nodes"]

_Node = dict[str, Any]
#: Node kinds that can start an initializer (attributes and types cannot).
_EXPRESSIONS = ("Expr", "Literal", "Cleanups", "Operator")


def initializer_nodes(node: _Node) -> list[_Node]:
    """The initializer of a variable, field or parameter."""
    return [
        child
        for child in ast_inner(node)
        if isinstance(child, dict) and str(child.get("kind")).endswith(_EXPRESSIONS)
    ]


def destructor_subobjects(record: _Node) -> tuple[list[_Node], list[_Node]]:
    """Direct bases and by-value fields destroyed at an inline destructor."""
    return (
        [node for node in record.get("bases", ()) if isinstance(node, dict)],
        [
            node
            for node in ast_inner(record)
            if isinstance(node, dict) and node.get("kind") == "FieldDecl"
        ],
    )
