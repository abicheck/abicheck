# SPDX-License-Identifier: Apache-2.0
"""A small expression evaluator for closed integer branches in Clang ASTs."""

from __future__ import annotations

from collections.abc import Mapping

from abicheck.buildsource.source_extractors.clang_member_pointer import _ref
from abicheck.buildsource.source_extractors.clang_variadic_selectors import _operand
from abiforge.checkers.sysv_contextual_guards import Node, children


def evaluate(node: Node, constants: Mapping[str, int]) -> int | None:
    node = _operand(node)
    parts = children(node)
    kind = node.get("kind")
    if kind == "IntegerLiteral":
        text = str(node.get("value", ""))
        return int(text) if text.isdecimal() and len(text) < 10 else None
    if kind == "CXXBoolLiteralExpr":
        return int(node["value"])
    if kind == "DeclRefExpr":
        return constants.get(_ref(node))
    if (
        kind == "MemberExpr"
        and len(parts) == 1
        and parts[0].get("kind") == "CXXThisExpr"
    ):
        return constants.get(node.get("referencedMemberDecl", ""))
    if kind == "UnaryOperator" and node.get("opcode") == "!" and len(parts) == 1:
        value = evaluate(parts[0], constants)
        return None if value is None else int(not value)
    if kind == "ConditionalOperator" and len(parts) == 3:
        selector = evaluate(parts[0], constants)
        return (
            None
            if selector is None
            else evaluate(parts[1 if selector else 2], constants)
        )
    if kind != "BinaryOperator" or len(parts) != 2:
        return None
    op = node.get("opcode")
    return _evaluate_binary(op, parts[0], parts[1], constants)


def _evaluate_binary(
    op: str | None, left_node: Node, right_node: Node, constants: Mapping[str, int]
) -> int | None:
    left = evaluate(left_node, constants)
    if left is None:
        return None
    if (op, bool(left)) in {("&&", False), ("||", True)}:
        return int(bool(left))
    right = evaluate(right_node, constants)
    if right is None:
        return None
    if op in _OPERATORS:
        return _OPERATORS[op](left, right)
    if op in {"/", "%"} and left >= 0 and right > 0:
        return left // right if op == "/" else left % right
    if op == ">>" and 0 <= right < 32 and left >= 0:
        return left >> right
    return None


def local_value(statement: Node, values: dict[str, int]) -> bool:
    if statement.get("kind") != "DeclStmt" or len(children(statement)) != 1:
        return False
    decl = children(statement)[0]
    if decl.get("kind") != "VarDecl" or len(children(decl)) != 1:
        return False
    number = evaluate(children(decl)[0], values)
    if number is None:
        return False
    values[decl["id"]] = number
    return True


_OPERATORS = {
    "==": lambda left, right: int(left == right),
    "!=": lambda left, right: int(left != right),
    "&": lambda left, right: left & right,
    "|": lambda left, right: left | right,
    "&&": lambda left, right: int(bool(left and right)),
    "||": lambda left, right: int(bool(left or right)),
}
