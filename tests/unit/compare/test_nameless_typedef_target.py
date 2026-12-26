# SPDX-License-Identifier: Apache-2.0
"""An alias that names another specialization names another type.

Bug class: a rule for a tag that was only respelled (``typedef struct T T;``
against ``typedef struct { ... } T;``) also took ``vec<float, 8>`` against
``vec<float, 16>`` for one declaration with two tags.
"""

from __future__ import annotations

import pytest

from abicheck.checker import compare
from abicheck.model import AbiSnapshot, Function, Param, RecordType, TypeField


def _side(target: str) -> AbiSnapshot:
    return AbiSnapshot(
        library="l",
        version="1",
        functions=[
            Function(
                name="use",
                mangled="_Z3useP1V",
                return_type="void",
                params=[Param(name="p", type="V *")],
            )
        ],
        types=[
            RecordType(
                name=target,
                kind="struct",
                size_bits=32,
                alignment_bits=32,
                fields=[TypeField(name="x", type="int", offset_bits=0)],
            )
        ],
        typedefs={"V": target},
    )


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("vec<8>", "vec<16>"),
        ("vec<a::X>", "vec<b::X>"),
        ("n::vec<a::X>", "n::vec<a::Y>"),
        ("vec<vec<int> >", "vec<vec<long> >"),
        ("vec<8>", "plain"),
        ("plain", "vec<8>"),
    ],
)
def test_other_arguments_retarget_the_alias(before: str, after: str) -> None:
    found = compare(_side(before), _side(after)).changes
    assert "typedef_base_changed" in {c.kind.value for c in found}


def test_another_plain_tag_does_not() -> None:
    found = compare(_side("tag_a"), _side("tag_b")).changes
    assert "typedef_base_changed" not in {c.kind.value for c in found}
