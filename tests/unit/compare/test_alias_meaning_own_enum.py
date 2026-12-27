# SPDX-License-Identifier: Apache-2.0
"""An enum that changed its size is one finding where the snapshots kept no
resolved names, as in a header snapshot compared at binary depth."""

from __future__ import annotations

import pytest

from abicheck.checker import compare
from abicheck.model import (
    AbiSnapshot,
    EnumMember,
    EnumType,
    Function,
    Param,
    RecordType,
    TypeField,
    Visibility,
)
from abicheck.model.abi_fundamental import AbiFundamental, FundamentalEncoding
from abicheck.model.fact import Fact

SLOTS = ("return", "param", "field")
RETYPES = {
    "return": "func_return_changed",
    "param": "func_params_changed",
    "field": "type_field_type_changed",
}


def _side(
    slot: str,
    size: int,
    spelled: str,
    enums: tuple[str, ...],
    typedefs: dict[str, str],
) -> AbiSnapshot:
    fact = Fact.present(AbiFundamental(FundamentalEncoding.UNSIGNED, size, size))
    in_result, in_param = slot == "return", slot == "param"
    function = Function(
        name="f",
        mangled="f",
        return_type=spelled if in_result else "void",
        return_type_abi_fact=fact if in_result else None,
        params=[Param(name="a", type=spelled, type_abi_fact=fact)] if in_param else [],
        visibility=Visibility.PUBLIC,
    )
    field = TypeField(name="m", type=spelled, offset_bits=0, type_abi_fact=fact)
    record = RecordType(name="R", kind="struct", size_bits=64, fields=[field])
    return AbiSnapshot(
        library="lib.so",
        version=str(size),
        functions=[function],
        types=[record] if slot == "field" else [],
        typedefs=typedefs,
        enums=[
            EnumType(
                name=name,
                members=[EnumMember("A", 0)],
                underlying_type="unsigned int" if size == 4 else "unsigned long",
            )
            for name in enums
        ],
    )


def _retyped(
    slot: str, spelled: str, enums: tuple[str, ...], typedefs: dict[str, str]
) -> bool:
    old, new = (_side(slot, size, spelled, enums, typedefs) for size in (4, 8))
    result = compare(old, new)
    found = (*result.changes, *result.out_of_surface_changes)
    return RETYPES[slot] in {c.kind.value for c in found}


@pytest.mark.parametrize("slot", SLOTS)
@pytest.mark.parametrize("name", ["Color", "ns::Color"])
@pytest.mark.parametrize("target", [None, "enum <enum>", "enum {}"])
def test_a_slot_of_a_declared_enum_is_not_reported_again(
    slot: str, name: str, target: str | None
) -> None:
    typedefs = {} if target is None else {name: target.format(name)}
    assert not _retyped(slot, name, (name,), typedefs)


@pytest.mark.parametrize("slot", SLOTS)
@pytest.mark.parametrize(
    ("enums", "typedefs"),
    [
        ((), {}),
        (("Other",), {}),
        # One name, an enum in one scope and an alias of another type elsewhere.
        (("Color",), {"ns::Color": "Shade"}),
        (("ns::Color",), {"Color": "Shade"}),
    ],
)
def test_a_name_with_another_meaning_still_shows_its_two_types(
    slot: str, enums: tuple[str, ...], typedefs: dict[str, str]
) -> None:
    assert _retyped(slot, "Color", enums, typedefs)
