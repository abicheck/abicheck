# SPDX-License-Identifier: Apache-2.0
"""The value of a non-type template default, whatever expression states it.

``N = 8``, ``N = 4 * 2`` and ``N = K`` give a caller one argument. Clang writes
the default as an unevaluated expression, so it is folded here: only integer
arithmetic whose every step stays inside a 32-bit ``int``, where neither
wrap-around nor the target's type widths can matter. Anything else has no value
here and keeps its spelling.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from .ast_inner import ast_inner

__all__ = ["bind_default_constants", "folded_default"]

Node = dict[str, Any]

#: On the ``referencedDecl`` of a default that names a constant: its value.
_VALUE_KEY = "_abicheck_value"
_SIGNED = frozenset({"char", "signed char", "short", "int", "long", "long long"})
_UNSIGNED = frozenset(
    {
        "unsigned char",
        "unsigned short",
        "unsigned int",
        "unsigned long",
        "unsigned long long",
        "char8_t",
        "char16_t",
        "char32_t",
    }
)
_LITERALS = frozenset({"IntegerLiteral", "CharacterLiteral", "CXXBoolLiteralExpr"})
_WRAPPERS = frozenset({"ParenExpr", "ConstantExpr", "SubstNonTypeTemplateParmExpr"})
_TEMPLATES = frozenset(
    {
        "ClassTemplateDecl",
        "FunctionTemplateDecl",
        "TypeAliasTemplateDecl",
        "VarTemplateDecl",
    }
)
_CONTEXTS = frozenset(
    {
        "TranslationUnitDecl",
        "NamespaceDecl",
        "LinkageSpecDecl",
        "ExportDecl",
        "CXXRecordDecl",
    }
)
_LIMIT = 1 << 31


def _children(node: Node) -> list[Node]:
    return [child for child in ast_inner(node) if isinstance(child, dict)]


def _type_name(node: Node) -> str:
    declared = node.get("type")
    if not isinstance(declared, dict):
        return ""
    spelled = declared.get("desugaredQualType", declared.get("qualType"))
    return str(spelled or "").removeprefix("const ")


def bind_default_constants(root: Node, values: dict[str, Any]) -> None:
    """Give each constant a non-type default names its evaluated value."""
    if not values:
        return
    declared: dict[str, int] = {}
    references: list[Node] = []
    for path, node in _declarations(root, ()):
        if node.get("kind") == "VarDecl":
            value = values.get(path)
            if type(value) is int:
                declared[str(node.get("id"))] = value
        else:
            references.extend(_references(node))
    for reference in references:
        target = reference["referencedDecl"]
        if (value := declared.get(str(target.get("id")))) is not None:
            target[_VALUE_KEY] = value


def _declarations(node: Node, scope: tuple[str, ...]) -> Iterator[tuple[str, Node]]:
    """Constants with their qualified names, and non-type parameters."""
    for child in _children(node):
        kind = child.get("kind")
        name = child.get("name")
        inner = (*scope, str(name)) if name else scope
        if kind == "VarDecl":
            yield "::".join(inner), child
        elif kind in _CONTEXTS:
            yield from _declarations(child, inner)
        elif kind in _TEMPLATES:
            for part in _children(child):
                if part.get("kind") == "NonTypeTemplateParmDecl":
                    yield "", part
                elif part.get("kind") == "CXXRecordDecl":
                    yield from _declarations(part, inner)


def _references(node: Node) -> Iterator[Node]:
    target = node.get("referencedDecl")
    if node.get("kind") == "DeclRefExpr" and isinstance(target, dict):
        yield node
    for child in _children(node):
        yield from _references(child)


def folded_default(expression: Node, parameter: Node) -> str | None:
    """The canonical text of a default's value, or ``None`` when not folded."""
    declared = _type_name(parameter)
    if declared != "bool" and declared not in _SIGNED | _UNSIGNED:
        return None
    value = _fold(expression)
    if value is None or not _representable(value, declared):
        return None
    if declared == "bool":
        return "true" if value else "false"
    return str(value)


def _representable(value: int, declared: str) -> bool:
    if declared == "bool":
        return True
    if declared == "char":
        return 0 <= value < 128  # its sign is the target's
    if declared == "signed char":
        return -128 <= value < 128
    return declared in _SIGNED or (declared in _UNSIGNED and value >= 0)


def _bounded(value: int, declared: str) -> int | None:
    if declared not in _SIGNED | _UNSIGNED | {"bool"}:
        return None
    if not -_LIMIT <= value < _LIMIT or (declared in _UNSIGNED and value < 0):
        return None
    return value


def _fold(node: Node) -> int | None:
    kind = node.get("kind")
    declared = _type_name(node)
    operands = _children(node)
    if kind in _LITERALS:
        try:
            value = int(node.get("value", ""))
        except (TypeError, ValueError):
            return None
        return value if declared in _SIGNED | _UNSIGNED | {"bool"} else None
    if kind == "DeclRefExpr":
        target = node.get("referencedDecl")
        bound = target.get(_VALUE_KEY) if isinstance(target, dict) else None
        return bound if isinstance(bound, int) else None
    if len(operands) == 1:
        operand = _fold(operands[0])
        if operand is None:
            return None
        if kind in _WRAPPERS:
            return operand
        if kind == "ImplicitCastExpr":
            if node.get("castKind") == "IntegralToBoolean":
                return int(operand != 0)
            if node.get("castKind") in ("LValueToRValue", "NoOp"):
                return operand
            fits = (
                node.get("castKind") == "IntegralCast"
                and declared not in ("char", "signed char", "short", "unsigned char")
                and declared != "unsigned short"
            )
            return _bounded(operand, declared) if fits else None
        if kind == "UnaryOperator":
            return _unary(str(node.get("opcode")), operand, declared)
        return None
    if kind == "BinaryOperator" and len(operands) == 2:
        left, right = _fold(operands[0]), _fold(operands[1])
        if left is None or right is None:
            return None
        result = _binary(str(node.get("opcode")), left, right)
        return None if result is None else _bounded(result, declared)
    return None


def _unary(opcode: str, value: int, declared: str) -> int | None:
    results = {"+": value, "-": -value, "~": ~value, "!": int(not value)}
    result = results.get(opcode)
    return None if result is None else _bounded(result, declared)


def _binary(opcode: str, left: int, right: int) -> int | None:
    if opcode in ("/", "%"):
        if left < 0 or right <= 0:
            return None
        return left // right if opcode == "/" else left % right
    if opcode in ("<<", ">>"):
        if left < 0 or not 0 <= right < 32:
            return None
        return left << right if opcode == "<<" else left >> right
    results = {
        "+": left + right,
        "-": left - right,
        "*": left * right,
        "&": left & right,
        "|": left | right,
        "^": left ^ right,
        "&&": int(bool(left and right)),
        "||": int(bool(left or right)),
        "==": int(left == right),
        "!=": int(left != right),
        "<": int(left < right),
        "<=": int(left <= right),
        ">": int(left > right),
        ">=": int(left >= right),
    }
    return results.get(opcode)
