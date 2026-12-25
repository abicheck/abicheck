# SPDX-License-Identifier: Apache-2.0
"""Read ``operand <= constant`` out of a constraint, in one spelling.

``sizeof(T) < 5`` and ``sizeof(T) <= 4`` accept the same types. A strict bound
on an operand clang gives an integer type is stated inclusively. A dependent
operand (``T::value < 5``) can have any type, so it keeps what is written.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .ast_inner import ast_inner

__all__ = ["IntegerBound", "integer_bound"]

_MIRRORED = {"<": ">", "<=": ">=", ">": "<", ">=": "<=", "==": "=="}
_INTEGERS = frozenset(
    {
        "char",
        "signed char",
        "unsigned char",
        "short",
        "unsigned short",
        "int",
        "unsigned int",
        "long",
        "unsigned long",
        "long long",
        "unsigned long long",
        "__int128",
        "unsigned __int128",
    }
)


@dataclass(frozen=True)
class IntegerBound:
    operand: dict[str, Any]
    opcode: str
    constant: int
    #: The type the constant is written with, when the operand's own is not
    #: known: ``x < 5u`` converts a negative ``x``, ``x < 5`` does not.
    constant_type: str


def _type_name(node: dict[str, Any]) -> str:
    spelled = node.get("type") or {}
    name = str(spelled.get("desugaredQualType") or spelled.get("qualType") or "")
    return name.removeprefix("const ")


def _constant(node: dict[str, Any]) -> tuple[int, str] | None:
    while node.get("kind") in {"ImplicitCastExpr", "ParenExpr"}:
        inner = [c for c in ast_inner(node) if isinstance(c, dict)]
        if len(inner) != 1:
            return None
        node = inner[0]
    value = node.get("value") if node.get("kind") == "IntegerLiteral" else None
    if isinstance(value, str) and value.isdigit():
        return int(value), _type_name(node)
    return None


def _is_alignment(node: dict[str, Any]) -> bool:
    return node.get("kind") == "UnaryExprOrTypeTraitExpr" and "alignof" in str(
        node.get("name")
    )


def _inclusive(opcode: str, constant: int) -> tuple[str, int]:
    """The same set of integers, stated with ``<=`` or ``>=``."""
    if opcode == ">":
        return ">=", constant + 1
    if opcode == "<" and constant > 0:
        return "<=", constant - 1
    return opcode, constant


def _power_of_two(opcode: str, constant: int) -> int:
    """The bound an alignment, always a power of two, can reach."""
    if constant < 1:
        return constant
    if opcode == "<=":
        return 1 << (constant.bit_length() - 1)
    return 1 << (constant - 1).bit_length()


def integer_bound(expr: dict[str, Any]) -> IntegerBound | None:
    """The bound *expr* states on one operand, or ``None``."""
    opcode = str(expr.get("opcode"))
    if expr.get("kind") != "BinaryOperator" or opcode not in _MIRRORED:
        return None
    inner = [c for c in ast_inner(expr) if isinstance(c, dict)]
    if len(inner) != 2:
        return None
    left, right = (_constant(side) for side in inner)
    if (left is None) == (right is None):
        return None
    if left is not None:
        operand, opcode, (constant, constant_type) = inner[1], _MIRRORED[opcode], left
    else:
        assert right is not None
        operand, (constant, constant_type) = inner[0], right
    if _type_name(operand) not in _INTEGERS:
        return IntegerBound(operand, opcode, constant, constant_type)
    opcode, constant = _inclusive(opcode, constant)
    if _is_alignment(operand) and opcode in ("<=", ">="):
        constant = _power_of_two(opcode, constant)
    if (opcode, constant) == ("<=", 1) and operand.get(
        "kind"
    ) == "UnaryExprOrTypeTraitExpr":
        opcode = "=="  # no size and no alignment is zero
    return IntegerBound(operand, opcode, constant, "")
