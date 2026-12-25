# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""A sized union that names no member was not described, not emptied."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from abicheck.checker import compare
from abicheck.extract.dwarf_variable_alignment import omits_union_members
from abicheck.model import AbiSnapshot, Function, Param, RecordType, TypeField


def _side(size: int | None, *members: str, opaque: bool = False) -> AbiSnapshot:
    return AbiSnapshot(
        library="l",
        version="1",
        types=[
            RecordType(
                name="U",
                kind="union",
                is_union=True,
                is_opaque=opaque,
                size_bits=size,
                fields=[TypeField(name=m, type="int", offset_bits=0) for m in members],
            )
        ],
        functions=[
            Function(
                name="f",
                mangled="f",
                return_type="int",
                params=[Param(name="u", type="U *")],
            )
        ],
    )


def _removed(old: AbiSnapshot, new: AbiSnapshot) -> bool:
    return any(c.kind.value == "union_field_removed" for c in compare(old, new).changes)


@pytest.mark.parametrize(
    ("new", "removed"),
    [
        (_side(32), False),
        (_side(64), False),
        (_side(32, "a"), True),
        # An empty union has size 0 in C and 1 byte in C++.
        (_side(0), True),
        (_side(8), True),
    ],
)
def test_absent_members_are_not_removed_ones(new, removed) -> None:
    assert _removed(_side(32, "a", "b"), new) is removed


@pytest.mark.parametrize(
    ("tag", "size", "children", "omitted"),
    [
        ("DW_TAG_union_type", 8, [], True),
        ("DW_TAG_union_type", 8, ["DW_TAG_typedef"], True),
        ("DW_TAG_union_type", 8, ["DW_TAG_member"], False),
        ("DW_TAG_union_type", 1, [], False),
        ("DW_TAG_union_type", 0, [], False),
        # An over-aligned empty class has a size and no member.
        ("DW_TAG_structure_type", 64, [], False),
    ],
)
def test_only_a_sized_union_can_omit_them(tag, size, children, omitted) -> None:
    die = SimpleNamespace(
        tag=tag, attributes={"DW_AT_byte_size": SimpleNamespace(value=size)}
    )
    kids = [SimpleNamespace(tag=t) for t in children]
    assert omits_union_members(die, kids) is omitted
