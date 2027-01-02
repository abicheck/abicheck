# SPDX-License-Identifier: Apache-2.0
"""Join a bit-field to a public by-value slot only with matching evidence."""

import pytest

from abicheck.compare.value_parameter_convention import asymmetric_parameter_changes
from abicheck.model import (
    AbiSnapshot,
    Fact,
    Function,
    Param,
    RecordType,
    TypeField,
    Visibility,
)
from abicheck.model.dwarf_facts import DwarfMetadata, StructLayout
from abicheck.model.elf_facts import ElfMetadata, ElfSymbol


def _side(header, offset):
    funcs = [
        Function(
            name=s,
            mangled=s,
            return_type="int",
            params=[Param("x", "Data", type_identities_fact=Fact.present(("Data",)))],
            visibility=Visibility.PUBLIC,
        )
        for s in ("first", "_Z5other4Data", "next")
    ]
    record = RecordType(
        "Data",
        "struct",
        size_bits=64,
        fields=[TypeField("value", "unsigned int", offset, True, 8)],
    )
    snap = AbiSnapshot(
        library="libp.so",
        version="v",
        from_headers=header,
        language_profile="c",
        types=[record],
        functions=funcs,
    )
    snap.elf = ElfMetadata(
        machine="EM_X86_64",
        elf_class=64,
        symbols=[ElfSymbol(name=f.name) for f in funcs],
    )
    if not header:
        snap.declarations.debug_layout = DwarfMetadata(
            has_dwarf=True, structs={"Data": StructLayout("Data", 8)}
        )
    return snap


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize(
    "gap",
    [
        "none",
        "ambiguous",
        "other_slot",
        "pointer",
        "unknown_width",
        "unknown_offset",
        "unknown_identity",
        "qualified",
        "union",
        "conflict",
        "no_export",
        "paired",
        "missing",
        "not_amd64",
    ],
)
def test_bitfield_join(reverse, gap):
    h, d = _side(True, 8), _side(False, 32)
    t = d.declarations.types[0]
    if gap == "ambiguous":
        t.fields.append(t.fields[0])
    if gap == "qualified":
        t.qualified_name = "inner::Data"
    if gap == "union":
        t.is_union = True
    if gap == "unknown_width":
        t.fields[0].bitfield_bits = None
    if gap == "unknown_offset":
        t.fields[0].offset_bits = None
    if gap == "conflict":
        d.declarations.debug_layout.struct_odr_conflicts["Data"] = [
            StructLayout("Data", 16)
        ]
    if gap == "paired":
        h.declarations.debug_layout = d.declarations.debug_layout
    if gap == "missing":
        d.declarations.debug_layout = None
    if gap == "no_export":
        h.elf.symbols = []
    if gap == "not_amd64":
        h.elf.elf_class = 32
    for f in d.declarations.functions:
        p = f.params[0]
        if gap == "other_slot":
            f.params.insert(0, Param("i", "int"))
        if gap == "pointer":
            p.pointer_depth = 1
        if gap == "unknown_identity":
            p.type_identities_fact = None
    changes = (
        asymmetric_parameter_changes(d, h)
        if reverse
        else asymmetric_parameter_changes(h, d)
    )
    if gap != "none":
        assert changes == []
        return
    (change,) = changes
    assert change.kind.value == "type_field_offset_changed"
    assert change.affected_symbols == ["first", "next"]
    assert (change.old_value, change.new_value) == (
        ("32", "8") if reverse else ("8", "32")
    )
