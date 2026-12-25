# SPDX-License-Identifier: Apache-2.0
"""The canonical forms of a template default, without a compiler."""

from __future__ import annotations

import pytest

from abicheck.extract.headers.clang.integral_constant_probe import (
    NEGATIVE,
    NON_NEGATIVE,
    NOT_CONSTANT,
    integral_value,
    probed_constants,
)
from abicheck.extract.headers.clang.template_default_values import folded_default
from abicheck.model.type_trait_shorthands import expand_trait_aliases


def _literal(value, type_="int"):
    return {
        "kind": "IntegerLiteral",
        "value": str(value),
        "type": {"qualType": type_},
    }


def _binary(opcode, left, right, type_="int"):
    return {
        "kind": "BinaryOperator",
        "opcode": opcode,
        "type": {"qualType": type_},
        "inner": [left, right],
    }


@pytest.mark.parametrize(
    "opcode,left,right,expected",
    [
        ("*", 4, 2, "8"),
        ("-", 1, 9, "-8"),
        ("<<", 1, 4, "16"),
        ("%", 7, 4, "3"),
        ("/", 7, 2, "3"),
        ("|", 8, 1, "9"),
        ("<", 1, 2, "1"),
        # Undefined, or an answer the language does not fix for every operand.
        ("/", 7, 0, None),
        ("/", -7, 2, None),
        ("<<", 1, 32, None),
        ("<<", -1, 1, None),
        # Outside a 32-bit int: overflow, or a width this module does not know.
        ("*", 65536, 65536, None),
        ("+", 2147483647, 1, None),
    ],
)
def test_integer_arithmetic_folds_only_where_it_is_exact(opcode, left, right, expected):
    expression = _binary(opcode, _literal(left), _literal(right))
    assert folded_default(expression, {"type": {"qualType": "int"}}) == expected


@pytest.mark.parametrize(
    "type_,value,expected",
    [
        ("bool", 1, "true"),
        ("bool", 0, "false"),
        ("unsigned int", 7, "7"),
        ("unsigned int", -7, None),
        ("char", 200, None),
        ("signed char", -100, "-100"),
        # An enumeration, a pointer or a dependent type keeps its spelling.
        ("Color", 1, None),
        ("T", 1, None),
    ],
)
def test_the_parameter_type_decides_the_canonical_text(type_, value, expected):
    assert folded_default(_literal(value), {"type": {"qualType": type_}}) == expected


def test_an_expression_with_an_unknown_part_does_not_fold():
    size = {"kind": "UnaryExprOrTypeTraitExpr", "type": {"qualType": "unsigned long"}}
    parameter = {"type": {"qualType": "int"}}
    assert folded_default(_binary("+", _literal(1), size), parameter) is None
    named = {
        "kind": "DeclRefExpr",
        "type": {"qualType": "const int"},
        "referencedDecl": {"id": "0x1", "kind": "VarDecl"},
    }
    assert folded_default(named, parameter) is None


@pytest.mark.parametrize(
    "written,expected",
    [
        ("std::decay_t<T>", "typename std::decay<T>::type"),
        ("typename std::decay_t<T>", "typename std::decay<T>::type"),
        (
            "std::enable_if_t<std::is_same_v<T, std::decay_t<U>>, int>",
            "typename std::enable_if<std::is_same<T, "
            "typename std::decay<U>::type>::value, int>::type",
        ),
        ("std::enable_if_t<(sizeof(T) > 4)>", None),
        ("std::enable_if_t<(sizeof(T) > 4", "unchanged"),
        # Not a standard shorthand: nothing is known about what it names.
        ("mine::decay_t<T>", "unchanged"),
        ("std::void_t<T>", "unchanged"),
        ("std::vector<my_t<T>>", "unchanged"),
    ],
)
def test_trait_shorthands_are_written_as_their_members(written, expected):
    if expected is None:
        expected = "typename std::enable_if<(sizeof(T) > 4)>::type"
    if expected == "unchanged":
        expected = written
    assert expand_trait_aliases(written) == expected
    assert expand_trait_aliases(expected) == expected


@pytest.mark.parametrize(
    "bits,state,expected",
    [
        (5, NON_NEGATIVE, 5),
        ((1 << 64) - 1, NON_NEGATIVE, (1 << 64) - 1),
        ((1 << 64) - 1, NEGATIVE, -1),
        (1 << 63, NEGATIVE, -(1 << 63)),
        (0, NOT_CONSTANT, None),
        (None, NON_NEGATIVE, None),
        (1 << 64, NON_NEGATIVE, None),
    ],
)
def test_probe_bits_read_as_the_signed_value(bits, state, expected):
    assert integral_value(bits, state) == expected


def _constant(name, type_, **extra):
    node = {"kind": "VarDecl", "name": name, "type": {"qualType": type_}, "init": "c"}
    return {**node, **extra}


def test_only_nameable_arithmetic_constants_are_probed():
    """A probe that cannot compile costs every constant its value."""
    record = {
        "kind": "CXXRecordDecl",
        "name": "C",
        "tagUsed": "class",
        "inner": [
            _constant("hidden", "const int"),
            {"kind": "AccessSpecDecl", "access": "public"},
            _constant("shown", "const int"),
        ],
    }
    root = {
        "kind": "TranslationUnitDecl",
        "inner": [
            {"kind": "EnumDecl", "name": "Color"},
            {"kind": "EnumDecl", "name": "Both"},
            {"kind": "CXXRecordDecl", "name": "Both"},
            _constant("plain", "const int"),
            _constant("mutable_", "int"),
            _constant("color", "const Color"),
            _constant("both", "const Both"),
            _constant("object", "const Widget"),
            _constant("ratio", "const double"),
            _constant("running", "double"),
            _constant("table", "const double[2]"),
            _constant("twice", "const int"),
            _constant("twice", "const int"),
            {"kind": "NamespaceDecl", "inner": [_constant("unnamed", "const int")]},
            {
                "kind": "NamespaceDecl",
                "name": "std",
                "inner": [_constant("library", "const int")],
            },
            {
                "kind": "NamespaceDecl",
                "name": "n",
                "inner": [
                    _constant("scoped", "const bool"),
                    _constant("wide", "const long double"),
                ],
            },
            record,
        ],
    }
    integral, floating = probed_constants(root)
    assert floating == [("ratio",), ("n", "wide")]
    assert integral == [
        ("plain",),
        ("color",),
        ("n", "scoped"),
        ("C", "shown"),
    ]
