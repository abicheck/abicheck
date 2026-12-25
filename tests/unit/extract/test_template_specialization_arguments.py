# SPDX-License-Identifier: Apache-2.0
"""The arguments of a partial specialization, by the pattern's own positions."""

from __future__ import annotations

import pytest

from abicheck.extract.headers.clang.template_rows import specialization_arguments


def _pattern(argument: str, *parameters: tuple[str, str]) -> dict[str, object]:
    kinds = {
        "constant": "NonTypeTemplateParmDecl",
        "type": "TemplateTypeParmDecl",
    }
    return {
        "kind": "ClassTemplatePartialSpecializationDecl",
        "inner": [
            {"kind": "TemplateArgument", "type": {"qualType": argument}},
            *({"kind": kinds[kind], "name": name} for kind, name in parameters),
        ],
    }


@pytest.mark.parametrize(
    ("argument", "parameters", "expected"),
    [
        # ``Signed<Count>`` of ``template <int Size> using Signed = _BitInt(Size)``.
        ("_BitInt(Size)", [("constant", "Count")], "_BitInt(type-param-0)"),
        (
            "unsigned _BitInt(Size)",
            [("constant", "N")],
            "unsigned _BitInt(type-param-0)",
        ),
        # The pattern's own name.
        ("_BitInt(Count)", [("constant", "Count")], "_BitInt(type-param-0)"),
        # Only a constant can be the width.
        (
            "_BitInt(Size)",
            [("type", "T"), ("constant", "Count")],
            "_BitInt(type-param-1)",
        ),
        # Which of two constants it is, is not known.
        (
            "_BitInt(Size)",
            [("constant", "A"), ("constant", "B")],
            "_BitInt(type-param-?)",
        ),
        ("_BitInt(24)", [("constant", "Count")], "_BitInt(24)"),
        ("Size *", [("constant", "Count")], "Size *"),
    ],
)
def test_a_width_named_by_an_alias_is_the_patterns_constant(
    argument: str, parameters: list[tuple[str, str]], expected: str
) -> None:
    levels = (tuple(name for _, name in parameters),)
    pattern = _pattern(argument, *parameters)
    assert specialization_arguments(pattern, levels) == [expected]
