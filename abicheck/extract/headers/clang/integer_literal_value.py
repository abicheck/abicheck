# SPDX-License-Identifier: Apache-2.0
"""Read a direct integer or character initializer from compiler AST evidence."""

from __future__ import annotations

from typing import Any

from .ast_inner import ast_inner

Node = dict[str, Any]


def _type(node: Node) -> str:
    return str(node.get("type", {}).get("qualType", ""))


def initialized_int_value(node: Node) -> int | None:
    """Resolve a direct literal for a constexpr int, including character promotion."""
    if node.get("constexpr") is not True or _type(node) != "const int":
        return None
    sign = 1
    while True:
        children = ast_inner(node)
        if len(children) != 1 or not isinstance(children[0], dict):
            return None
        node = children[0]
        kind = node.get("kind")
        node_type = _type(node)
        if kind in {"ConstantExpr", "ParenExpr"}:
            continue
        if kind == "ImplicitCastExpr" and node.get("castKind") == "IntegralCast":
            if node_type in {"int", "const int"}:
                continue
            return None
        if kind == "UnaryOperator" and node_type == "int":
            op = node.get("opcode")
            if op in {"+", "-"}:
                if op == "-":
                    sign = -sign
                continue
        value = node.get("value")
        if kind == "IntegerLiteral" and node_type == "int":
            if (
                isinstance(value, str)
                and value.isascii()
                and value.isdecimal()
                and len(value) <= 10
            ):
                return sign * int(value)
        if kind == "CharacterLiteral" and type(value) is int:
            # Clang stores a sign-extended plain char in the unsigned 32-bit
            # CharacterLiteral field. With unsigned char the value is 0..255.
            if node_type == "char" and 0xFFFFFF80 <= value <= 0xFFFFFFFF:
                value -= 1 << 32
            if node_type == "char" and -128 <= value <= 255:
                return sign * value
            # This range fits int even on a target with 16-bit int.
            if node_type == "char32_t" and 0 <= value <= 32767:
                return sign * value
        return None
