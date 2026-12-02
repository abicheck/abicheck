# SPDX-License-Identifier: Apache-2.0
"""Normalize direct labels to statement positions in a Clang function body."""

from __future__ import annotations

from typing import Any

Node = dict[str, Any]
Position = tuple[int, ...]

_NESTED_SCOPES = frozenset({"LambdaExpr", "CXXRecordDecl", "BlockExpr"})
_UNSUPPORTED_JUMPS = frozenset({"AddrLabelExpr", "IndirectGotoStmt", "StmtExpr"})


def normalize_labels(body: Node) -> tuple[Node, dict[str, Position]]:
    """Strip label wrappers and map direct jumps to stable statement positions.

    Consecutive labels on one statement share its position. A final labeled
    null statement is the compound's end position, even if the null was
    explicit. For unresolved or indirect jumps keep the original body.
    """
    positions: dict[str, Position] = {}
    jumps: set[str] = set()
    valid = True

    def visit(node: Any, position: Position) -> Any:
        nonlocal valid
        if not isinstance(node, dict):
            return node
        kind = node.get("kind")
        if kind in _NESTED_SCOPES:
            return node
        if kind in _UNSUPPORTED_JUMPS:
            valid = False
            return node
        children = node.get("inner")
        if kind == "LabelStmt":
            label = node.get("declId")
            if (
                not isinstance(label, str)
                or not label
                or not isinstance(children, list)
                or len(children) != 1
                or not isinstance(children[0], dict)
                or positions.setdefault(label, position) != position
            ):
                valid = False
                return node
            return visit(children[0], position)
        if kind == "GotoStmt":
            target = node.get("targetLabelDeclId")
            if isinstance(target, str) and target:
                jumps.add(target)
            else:
                valid = False
        if not isinstance(children, list) or not children:
            return node
        lowered = [visit(child, (*position, i)) for i, child in enumerate(children)]
        if (
            kind == "CompoundStmt"
            and isinstance(children[-1], dict)
            and children[-1].get("kind") == "LabelStmt"
            and isinstance(lowered[-1], dict)
            and lowered[-1].get("kind") == "NullStmt"
        ):
            lowered.pop()
            return {**node, "inner": lowered}
        if any(a is not b for a, b in zip(children, lowered, strict=True)):
            return {**node, "inner": lowered}
        return node

    normalized = visit(body, ())
    return (
        (normalized, positions) if valid and jumps <= positions.keys() else (body, {})
    )
