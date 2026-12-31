# SPDX-License-Identifier: Apache-2.0
"""Compiled C bit-field signedness needs an unambiguous whole-record match."""

from __future__ import annotations

from copy import deepcopy

import pytest

from abicheck.extract.dwarf_layout_backfill import compiled_unsigned_bitfields
from abicheck.model import Fact, RecordType, TypeField
from abicheck.model.abi_fundamental import AbiFundamental, FundamentalEncoding
from abicheck.model.dwarf_facts import DwarfMetadata, FieldInfo, StructLayout

_SIGNED = AbiFundamental(FundamentalEncoding.SIGNED, 4, 4)
_UNSIGNED = AbiFundamental(FundamentalEncoding.UNSIGNED, 4, 4)


def _header() -> RecordType:
    return RecordType(
        "Packet",
        "struct",
        size_bits=64,
        alignment_bits=32,
        fields=[
            TypeField("prefix", "int", 0),
            TypeField("gap", "unsigned int", 32, is_bitfield=True, bitfield_bits=3),
            TypeField(
                "value",
                "int",
                35,
                is_bitfield=True,
                bitfield_bits=5,
                type_abi_fact=Fact.present(_SIGNED),
            ),
        ],
    )


def _layout() -> StructLayout:
    return StructLayout(
        "Packet",
        8,
        alignment=4,
        fields=[
            FieldInfo("prefix", "int", 0, 4, type_abi_fact=_SIGNED),
            FieldInfo("gap", "unsigned int", 4, 4, 0, 3, _UNSIGNED),
            FieldInfo("value", "unsigned int", 4, 4, 3, 5, _UNSIGNED),
        ],
    )


def _metadata(layout: StructLayout) -> DwarfMetadata:
    return DwarfMetadata(
        structs={layout.name: layout}, has_dwarf=True, odr_conflicts_observed=True
    )


def _unchanged(records: list[RecordType], metadata: DwarfMetadata) -> None:
    expected = deepcopy(records)
    actual = compiled_unsigned_bitfields(records, metadata)
    assert actual == expected
    # TypeField excludes this fact from dataclass equality.
    assert [[f.type_abi_fact for f in r.fields] for r in actual] == [
        [f.type_abi_fact for f in r.fields] for r in expected
    ]


def test_compiled_bitfield_replaces_both_spelling_and_encoding() -> None:
    record = _header()
    other = RecordType("Other", "struct")
    updated, untouched = compiled_unsigned_bitfields(
        [record, other], _metadata(_layout())
    )
    assert untouched == other
    expected = _header()
    expected.fields[-1].type = "unsigned int"
    assert updated == expected
    assert updated.fields[-1].type_abi_fact == Fact.present(_UNSIGNED)
    assert record.fields[-1].type == "int"
    assert record.fields[-1].type_abi_fact == Fact.present(_SIGNED)


@pytest.mark.parametrize(
    "fact", [None, _SIGNED, AbiFundamental(FundamentalEncoding.UNSIGNED, 8, 8)]
)
def test_unsigned_spelling_needs_an_unsigned_four_byte_fact(
    fact: AbiFundamental | None,
) -> None:
    layout = _layout()
    layout.fields[-1].type_abi_fact = fact
    _unchanged([_header()], _metadata(layout))


@pytest.mark.parametrize("spelling", ["int", "unsigned short", "alias"])
def test_unsigned_fact_alone_cannot_retype_a_field(spelling: str) -> None:
    layout = _layout()
    layout.fields[-1].type_name = spelling
    _unchanged([_header()], _metadata(layout))


@pytest.mark.parametrize(
    "mismatch",
    [
        "tag",
        "size",
        "union",
        "shorter",
        "sequence",
        "field_name",
        "field_width",
        "field_offset",
        "unknown_offset",
        "header_offset",
        "other_type",
        "other_offset",
        "unnamed",
        "ordinary_int",
        "not_int",
    ],
)
def test_no_partial_update_on_incomplete_match(mismatch: str) -> None:
    record, layout = _header(), _layout()
    field = layout.fields[-1]
    if mismatch == "tag":
        layout.name = "Other"
    elif mismatch == "size":
        layout.byte_size = 12
    elif mismatch == "union":
        layout.is_union = True
    elif mismatch == "shorter":
        layout.fields.pop(0)
    elif mismatch == "sequence":
        layout.fields[:2] = reversed(layout.fields[:2])
    elif mismatch == "field_name":
        field.name = "other"
    elif mismatch == "field_width":
        field.bit_size = 6
    elif mismatch == "field_offset":
        field.bit_offset = 4
    elif mismatch == "unknown_offset":
        field.byte_offset = None
    elif mismatch == "header_offset":
        record.fields[-1].offset_bits = None
    elif mismatch == "other_type":
        layout.fields[0].type_name = "float"
    elif mismatch == "other_offset":
        layout.fields[0].byte_offset = 1
    elif mismatch == "unnamed":
        record.fields[-1].name = field.name = ""
    elif mismatch == "ordinary_int":
        record.fields[-1].is_bitfield = False
        record.fields[-1].bitfield_bits = None
        field.bit_size = 0
    else:
        assert mismatch == "not_int"
        record.fields[-1].type = "short"
    _unchanged([record], _metadata(layout))


def test_ambiguous_header_and_conflicting_compilation_units() -> None:
    metadata = _metadata(_layout())
    _unchanged([_header(), _header()], metadata)
    other = _layout()
    other.fields[-1].type_name = "int"
    other.fields[-1].type_abi_fact = _SIGNED
    metadata.struct_odr_conflicts["Packet"] = [other]
    _unchanged([_header()], metadata)


def test_multiple_candidates_are_reconciled_together() -> None:
    record, layout = _header(), _layout()
    record.fields[1].type = "int"
    record.fields[1].type_abi_fact = Fact.present(_SIGNED)
    # A plain and an explicitly signed field can both appear as int in
    # the header. Only the compiled unsigned fields should change.
    record.fields.append(
        TypeField(
            "signed_tail",
            "int",
            40,
            is_bitfield=True,
            bitfield_bits=1,
            type_abi_fact=Fact.present(_SIGNED),
        )
    )
    layout.fields.append(FieldInfo("signed_tail", "int", 4, 4, 8, 1, _SIGNED))
    (result,) = compiled_unsigned_bitfields([record], _metadata(layout))
    assert [field.type for field in result.fields] == [
        "int",
        "unsigned int",
        "unsigned int",
        "int",
    ]
    assert [field.type_abi_fact for field in result.fields[1:]] == [
        Fact.present(_UNSIGNED),
        Fact.present(_UNSIGNED),
        Fact.present(_SIGNED),
    ]
    layout.fields[2].type_abi_fact = None
    _unchanged([record], _metadata(layout))


@pytest.mark.parametrize(
    ("producer", "arch", "tag", "encoding", "size", "width", "expected"),
    [
        (
            "GNU C17 13.3 -funsigned-bitfields",
            "x64",
            "base_type",
            7,
            4,
            3,
            "unsigned int",
        ),
        ("GNU C17 -fno-signed-bitfields", "x64", "base_type", 7, 4, 3, "unsigned int"),
        (
            "GNU C17 -funsigned-bitfields -fsigned-bitfields",
            "x64",
            "base_type",
            7,
            4,
            3,
            "__unknown__",
        ),
        ("GNU C17 13.3", "x64", "base_type", 7, 4, 3, "__unknown__"),
        ("GNU C++17 -funsigned-bitfields", "x64", "base_type", 7, 4, 3, "__unknown__"),
        ("GNU C17 -funsigned-bitfields", "ARM", "base_type", 7, 4, 3, "__unknown__"),
        ("GNU C17 -funsigned-bitfields", "x64", "typedef", 7, 4, 3, "__unknown__"),
        ("GNU C17 -funsigned-bitfields", "x64", "base_type", 5, 4, 3, "__unknown__"),
        ("GNU C17 -funsigned-bitfields", "x64", "base_type", 7, 8, 3, "__unknown__"),
        ("GNU C17 -funsigned-bitfields", "x64", "base_type", 7, 4, 0, "__unknown__"),
    ],
)
def test_gcc13_unnamed_unsigned_base(
    monkeypatch: pytest.MonkeyPatch,
    producer: str,
    arch: str,
    tag: str,
    encoding: int,
    size: int,
    width: int,
    expected: str,
) -> None:
    from types import SimpleNamespace as Node

    from abicheck.extract import dwarf_records

    base = Node(
        tag=f"DW_TAG_{tag}",
        attributes={
            "DW_AT_encoding": Node(value=encoding),
            "DW_AT_byte_size": Node(value=size),
        },
    )
    field = Node(attributes={"DW_AT_bit_size": Node(value=width)})
    cu = Node(
        dwarfinfo=Node(config=Node(machine_arch=arch, default_address_size=8)),
        get_top_DIE=lambda: Node(
            attributes={"DW_AT_producer": Node(value=producer.encode())}
        ),
    )
    monkeypatch.setattr(dwarf_records, "_resolve_type_die", lambda *_: base)
    assert dwarf_records.bitfield_type_name(field, cu, "__unknown__") == expected
    assert dwarf_records.bitfield_type_name(field, cu, "int") == "int"
