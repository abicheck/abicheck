# SPDX-License-Identifier: Apache-2.0
"""The value of a template's constant, whatever expression states it.

``N = 8``, ``N = 4 * 2`` and ``N = K`` give a caller one argument. Clang writes
the default as an unevaluated expression, so it is folded here: only integer
arithmetic whose every step stays inside a 32-bit ``int``, or 64 bits of a
``long long``, where neither wrap-around nor the target's type widths can
matter. Anything else has no value here and keeps its spelling. A static data
member and an enumerator of a class template are unevaluated in the same way
and are folded by the same rules; a ``double`` is folded too, because IEEE
arithmetic gives one answer everywhere.
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Mapping
from typing import Any

from .ast_inner import ast_inner

__all__ = [
    "bind_default_constants",
    "bind_references",
    "folded_constant",
    "folded_default",
    "folded_integer",
]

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
#: The types no target makes narrower than 64 bits.
_WIDE = {"long long": 1 << 63, "unsigned long long": 1 << 64}


def _children(node: Node) -> list[Node]:
    return [child for child in ast_inner(node) if isinstance(child, dict)]


def _type_name(node: Node) -> str:
    declared = node.get("type")
    if not isinstance(declared, dict):
        return ""
    spelled = declared.get("desugaredQualType", declared.get("qualType"))
    return str(spelled or "").removeprefix("const ")


def bind_default_constants(root: Node, values: dict[str, Any]) -> None:
    """Give each constant that a non-type default, or a constant of a class
    template, names its evaluated value."""
    declared: dict[str, int] = {}
    references: list[Node] = []
    for path, node in _declarations(root, ()):
        if path and node.get("kind") == "EnumDecl":
            _bind(list(_references(node)), declared)
            declared.update(_enumerators(node))
        elif path:
            value = values.get(path)
            if type(value) is int:
                declared[str(node.get("id"))] = value
        else:
            references.extend(_references(node))
    _bind(references, declared)


def _enumerators(enumeration: Node) -> Iterator[tuple[str, int]]:
    """``(declaration id, value)`` of each enumerator up to one without a value."""
    value = -1
    for constant in _children(enumeration):
        if constant.get("kind") != "EnumConstantDecl":
            continue
        written = [c for c in _children(constant) if "Attr" not in str(c.get("kind"))]
        current = _fold(written[0]) if written else value + 1
        if current is None:
            return
        value = current
        yield str(constant.get("id")), value


def _bind(references: list[Node], values: Mapping[str, int]) -> None:
    for reference in references:
        target = reference["referencedDecl"]
        if (value := values.get(str(target.get("id")))) is not None:
            target[_VALUE_KEY] = value


def bind_references(expression: Node, values: Mapping[str, int]) -> None:
    """Give each declaration *expression* names its value from *values*, keyed
    by declaration id."""
    if values:
        _bind(list(_references(expression)), values)


def _declarations(node: Node, scope: tuple[str, ...]) -> Iterator[tuple[str, Node]]:
    """Constants with their qualified names, and non-type parameters."""
    for child in _children(node):
        kind = child.get("kind")
        name = child.get("name")
        inner = (*scope, str(name)) if name else scope
        if kind == "VarDecl":
            yield "::".join(inner), child
        elif kind == "EnumDecl":
            yield "::".join((*scope, str(name or "enum"))), child
        elif kind in _CONTEXTS:
            yield from _declarations(child, inner)
        elif kind in _TEMPLATES:
            for part in _children(child):
                if part.get("kind") == "NonTypeTemplateParmDecl":
                    yield "", part
                elif part.get("kind") == "CXXRecordDecl":
                    yield from _declarations(part, inner)
                    yield from _pattern_constants(part)


def _pattern_constants(record: Node) -> Iterator[tuple[str, Node]]:
    """The static members and enumerations whose initializers may name one."""
    for child in _children(record):
        if child.get("kind") in ("VarDecl", "EnumDecl"):
            yield "", child
        elif child.get("kind") == "CXXRecordDecl":
            yield from _pattern_constants(child)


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


def folded_integer(expression: Node) -> int | None:
    """The value of an integral constant expression, or ``None``."""
    return _fold(expression)


def folded_constant(expression: Node, declaration: Node) -> str | None:
    """The canonical text of the value *declaration* is initialized with."""
    if _type_name(declaration) != "double":
        return folded_default(expression, declaration)
    value = _fold_double(expression)
    return None if value is None or not math.isfinite(value) else repr(value)


def _fold_double(node: Node) -> float | None:
    kind, operands = node.get("kind"), _children(node)
    if kind == "FloatingLiteral" and _type_name(node) == "double":
        try:
            return float(str(node.get("value")))
        except ValueError:
            return None
    if len(operands) == 1:
        if kind == "ImplicitCastExpr" and node.get("castKind") == "IntegralToFloating":
            integer = _fold(operands[0])
            return None if integer is None else float(integer)
        operand = _fold_double(operands[0])
        if kind in _WRAPPERS or operand is None:
            return operand
        if kind == "UnaryOperator" and node.get("opcode") in ("+", "-"):
            return -operand if node.get("opcode") == "-" else operand
        return None
    if (
        kind != "BinaryOperator"
        or len(operands) != 2
        or _type_name(node) != "double"
        or (left := _fold_double(operands[0])) is None
        or (right := _fold_double(operands[1])) is None
    ):
        return None
    opcode = node.get("opcode")
    if opcode == "/":
        return left / right if right else None
    results = {"+": left + right, "-": left - right, "*": left * right}
    return results.get(str(opcode))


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
    limit = _WIDE.get(declared, _LIMIT)
    if not -limit <= value < limit or (declared in _UNSIGNED and value < 0):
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
        if left < 0 or not 0 <= right < 64:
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
