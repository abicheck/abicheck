# SPDX-License-Identifier: Apache-2.0
"""Read a direct integer or character initializer from compiler AST evidence."""

from __future__ import annotations

from typing import Any

from .ast_inner import ast_inner

Node = dict[str, Any]
_SIGNED_TYPES = {"int", "long", "long long"}
_INTEGER_TYPES = _SIGNED_TYPES | {"unsigned " + name for name in _SIGNED_TYPES}


def _type(node: Node) -> str:
    metadata = node.get("type")
    return str(metadata.get("qualType", "")) if isinstance(metadata, dict) else ""


def initialized_int_value(node: Node, *, require_constexpr: bool = True) -> int | None:
    """Read an unconverted integer literal or a character promoted to int.

    A caller can establish constant storage independently of the AST's
    constexpr specifier. The type and initializer checks still apply.
    """
    declared = _type(node)
    target = declared.removeprefix("const ")
    if (
        (require_constexpr and node.get("constexpr") is not True)
        or target == declared
        or target not in _INTEGER_TYPES
    ):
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
            if target == "int" and node_type in {"int", "const int"}:
                continue
            return None
        if kind == "UnaryOperator" and node_type == target:
            op = node.get("opcode")
            if op == "+":
                continue
            if op == "-" and target in _SIGNED_TYPES:
                sign = -sign
                continue
        value = node.get("value")
        if kind == "IntegerLiteral" and node_type == target:
            if (
                isinstance(value, str)
                and value.isascii()
                and value.isdecimal()
                and len(value) <= 20
            ):
                return sign * int(value)
        if target == "int" and kind == "CharacterLiteral" and type(value) is int:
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
