# SPDX-License-Identifier: Apache-2.0
"""Match public pointer results before comparing direct base displacements."""

import pytest

from abicheck.compare.value_parameter_convention import asymmetric_parameter_changes
from abicheck.model import AbiSnapshot, Fact, Function, RecordType, Visibility
from abicheck.model.dwarf_facts import DwarfMetadata, StructLayout
from abicheck.model.elf_facts import ElfMetadata, ElfSymbol


def _side(header):
    offsets = {"L": 0, "R": 32} if header else {"R": 0, "L": 64}
    record = RecordType(
        "Pair",
        "struct",
        size_bits=96,
        bases=list(offsets),
        virtual_bases=[],
        base_offsets=offsets,
    )
    functions = [
        Function(
            name=s,
            mangled=s,
            params=[],
            visibility=Visibility.PUBLIC,
            return_type="Pair*" if header else "Pair *",
            return_pointer_depth=1,
            return_type_identities_fact=Fact.present(("Pair",)),
        )
        for s in ("second", "first")
    ]
    snap = AbiSnapshot(
        library="libp.so",
        version="v",
        from_headers=header,
        types=[record],
        functions=functions,
        language_profile="cpp",
    )
    snap.elf = ElfMetadata(
        machine="EM_X86_64",
        elf_class=64,
        symbols=[ElfSymbol(name=f.name) for f in functions],
    )
    if not header:
        snap.declarations.debug_layout = DwarfMetadata(
            has_dwarf=True, structs={"Pair": StructLayout("Pair", 12)}
        )
    return snap


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize(
    "gap",
    [
        "none",
        "unknown",
        "partial",
        "virtual",
        "same_offsets",
        "qualified",
        "odr",
        "no_export",
        "paired",
        "missing",
        "not_amd64",
        "identity",
        "pointer",
    ],
)
def test_mixed_result_base_offsets(reverse, gap):
    header, binary = _side(True), _side(False)
    record = binary.declarations.types[0]
    layout = binary.declarations.debug_layout
    if gap == "unknown":
        record.base_offsets["R"] = -1
    if gap == "partial":
        del record.base_offsets["L"]
    if gap == "virtual":
        record.virtual_bases_fact = Fact.present(["Q"])
    if gap == "same_offsets":
        record.base_offsets = {"L": 0, "R": 32}
    if gap == "qualified":
        record.qualified_name = "outer::Pair"
    if gap == "odr":
        layout.struct_odr_conflicts["Pair"] = [StructLayout("Pair", 20)]
    if gap == "no_export":
        header.elf.symbols = []
    if gap == "paired":
        header.declarations.debug_layout = layout
    if gap == "missing":
        binary.declarations.debug_layout = None
    if gap == "not_amd64":
        header.elf.machine = "EM_AARCH64"
    for fn in header.declarations.functions:
        if gap == "identity":
            fn.return_type_identities_fact = Fact.present(("Pair", "other::Pair"))
        if gap == "pointer":
            fn.return_pointer_depth = 2
    old, new = (binary, header) if reverse else (header, binary)
    changes = asymmetric_parameter_changes(old, new)
    if gap != "none":
        assert not changes
        return
    assert [c.kind.value for c in changes] == [
        "base_class_offset_changed",
        "base_class_offset_changed",
        "base_class_position_changed",
    ]
    assert all(c.affected_symbols == ["first", "second"] for c in changes)
    assert [(c.old_value, c.new_value) for c in changes[:2]] == (
        [("64", "0"), ("0", "32")] if reverse else [("32", "0"), ("0", "64")]
    )
