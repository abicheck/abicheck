# SPDX-License-Identifier: Apache-2.0
"""Which layout attributes the spelling of an unnamed class states."""

from __future__ import annotations

import pytest

from abicheck.extract.headers.clang.member_layout import layout_attributes
from abicheck.model.resolved_type import Unresolved


def _node(*attributes: dict) -> dict:
    return {"kind": "FieldDecl", "inner": list(attributes)}


def _aligned(value: int) -> dict:
    return {
        "kind": "AlignedAttr",
        "inner": [{"kind": "ConstantExpr", "value": str(value)}],
    }


PACKED = {"kind": "PackedAttr"}


@pytest.mark.parametrize(
    ("attributes", "held", "said"),
    [
        ((), "int", ""),
        ((PACKED,), "int", "packed"),
        ((PACKED,), "char", ""),
        ((PACKED,), "unsigned char[4]", ""),
        ((PACKED,), "", "packed"),
        (({"kind": "VisibilityAttr"},), "int", ""),
        ((PACKED, {"kind": "DeprecatedAttr"}), "int", "packed"),
        ((_aligned(8),), "int", "aligned(8)"),
        ((_aligned(4),), "int", ""),
        ((_aligned(4),), "short", "aligned(4)"),
        ((_aligned(4),), "char *", ""),
        ((_aligned(8), _aligned(32)), "int[2]", "aligned(32)"),
        ((PACKED, _aligned(8)), "int", "packed,aligned(8)"),
    ],
)  # fmt: skip
def test_what_moves_a_member_is_stated(attributes, held, said) -> None:
    assert layout_attributes(_node(*attributes), held) == said


@pytest.mark.parametrize(
    "attribute",
    [
        {"kind": "AlignedAttr", "inner": [{}]},
        {"kind": "MaxFieldAlignmentAttr"},
        {"kind": "MSStructAttr"},
    ],
)
def test_an_attribute_without_its_value_leaves_the_type_unknown(attribute) -> None:
    with pytest.raises(Unresolved):
        layout_attributes(_node(PACKED, attribute), "int")
