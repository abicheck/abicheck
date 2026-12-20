# SPDX-License-Identifier: Apache-2.0
"""Evidence and layout boundaries for ADR-095 stripped pointer loads."""

from __future__ import annotations

import itertools
from pathlib import Path

import pytest

from abicheck.compare.layout_build_config import build_config_sensitive_changes
from abicheck.model import AbiSnapshot, Function, Param
from abicheck.model.abi_fundamental import AbiFundamental, FundamentalEncoding
from abicheck.model.elf_facts import ElfMetadata, ElfSymbol, ElfVersionBinding
from abicheck.model.entities import RecordType, TypeField
from abicheck.model.export_read import ExportReadState
from abicheck.model.fact import Fact
from abicheck.model.member_kind import MemberKind
from abicheck.model.vocabulary import ParamKind, ScopeOrigin
from abicheck.serialization import load_snapshot, save_snapshot
from abicheck.storage.extension_fact_catalog import ELF_RDI_LOAD32_OFFSETS

_PUBLIC = ScopeOrigin.PUBLIC_HEADER
_WORD = AbiFundamental(FundamentalEncoding.UNSIGNED, 4, 4)


def _snap(
    offset: int, *, prefix: int = 1, names: tuple[str, ...] = ("read",)
) -> AbiSnapshot:
    funcs = [
        Function(
            name,
            name,
            "unsigned int",
            is_extern_c=True,
            origin=_PUBLIC,
            member_kind_fact=Fact.present(MemberKind.FREE),
            return_type_abi_fact=Fact.present(_WORD),
            params=[
                Param(
                    "p",
                    "const Item *",
                    kind=ParamKind.POINTER,
                    pointer_depth=1,
                    type_identities_fact=Fact.present(("Item",)),
                )
            ],
        )
        for name in names
    ]
    byte = AbiFundamental(FundamentalEncoding.UNSIGNED, 1, 1)
    fields = [
        TypeField(f"c{i}", "unsigned char", 8 * i, type_abi_fact=Fact.present(byte))
        for i in range(prefix)
    ]
    fields.append(
        TypeField("code", "unsigned int", 32, type_abi_fact=Fact.present(_WORD))
    )
    rec = RecordType("Item", "struct", 64, 32, fields, origin=_PUBLIC)
    symbols = [
        ElfSymbol(n, size=4, version_binding=ElfVersionBinding.UNVERSIONED)
        for n in names
    ]
    elf = ElfMetadata(
        machine="EM_X86_64",
        osabi="ELFOSABI_SYSV",
        ei_data="LSB",
        export_read=ExportReadState.COMPLETE,
        symbols=symbols,
        rdi_load32_offsets=dict.fromkeys(names, offset),
    )
    return AbiSnapshot(
        "libtest.so", "1", functions=funcs, types=[rec], elf=elf, from_headers=True
    )


class TestLoadAttribution:
    @pytest.mark.parametrize(
        "prefix,packed", [(1, {1, 2}), (2, {2}), (3, {3}), (4, set())]
    )
    def test_exact_transitions(self, prefix: int, packed: set[int]) -> None:
        # Between two noncanonical displacements neither side identifies
        # the member. Unchanged offsets also carry no evidence of drift.
        snapshots = {i: _snap(i, prefix=prefix) for i in range(1, 10)}
        expected = {(4, i) for i in packed} | {(i, 4) for i in packed}
        for x, y in itertools.product(snapshots, repeat=2):
            changes = build_config_sensitive_changes(snapshots[x], snapshots[y])
            assert len(changes) == int((x, y) in expected)
            if changes:
                (c,) = changes
                assert (c.field_name, c.old_value, c.new_value) == (
                    "code",
                    str(x),
                    str(y),
                )

    def test_multiple_readers_share_one_attribution(self) -> None:
        names = ("z_read", "a_read")
        changes = build_config_sensitive_changes(
            _snap(4, names=names), _snap(2, names=names[::-1])
        )
        (c,) = changes
        assert c.symbol == "Item" and c.affected_symbols == ["a_read", "z_read"]


@pytest.mark.parametrize(
    "damage",
    [
        "older",
        "partial",
        "ambiguous",
        "alias",
        "private",
        "opaque",
        "bitfield",
        "abi",
        "double_pointer",
        "layout",
        "convention",
        "untyped",
        "flags",
        "other_target",
        "missing_export",
        "duplicate_decl",
    ],
)
def test_unsupported_side_cannot_produce_load_evidence(damage: str) -> None:
    a, b = _snap(4), _snap(1)
    (rec,) = b.declarations.types
    (fn,) = b.declarations.functions
    elf = b.elf
    assert elf is not None
    if damage == "older":
        elf.rdi_load32_offsets = None
    elif damage == "partial":
        elf.export_read = ExportReadState.PARTIAL
    elif damage == "ambiguous":
        b.declarations.types.append(rec)
    elif damage == "alias":
        elf.symbols.append(elf.symbols[0])
    elif damage == "private":
        rec.origin = ScopeOrigin.PRIVATE_HEADER
    elif damage == "opaque":
        rec.is_opaque = True
    elif damage == "bitfield":
        rec.fields[0].is_bitfield = True
    elif damage == "abi":
        rec.fields[1].type_abi_fact = Fact.not_collected()
    elif damage == "double_pointer":
        fn.params[0].pointer_depth = 2
    elif damage == "layout":
        rec.fields[1].offset_bits = 24
    elif damage == "convention":
        fn.contract_attributes = ["ms_abi"]
    elif damage == "untyped":
        fn.params[0].type_identities_fact = Fact.not_collected()
    elif damage == "flags":
        b.ast_compile_args = ["-fpack-struct=1"]
    elif damage == "other_target":
        elf.machine = "EM_AARCH64"
    elif damage == "missing_export":
        elf.symbols.clear()
    elif damage == "duplicate_decl":
        b.declarations.functions.append(fn)
    assert build_config_sensitive_changes(a, b) == []
    assert build_config_sensitive_changes(b, a) == []


@pytest.mark.parametrize("bad", [True, 0, -1, 1 << 31, "4", 4.0, None])
def test_malformed_load_extension(bad: object) -> None:
    with pytest.raises(ValueError):
        ELF_RDI_LOAD32_OFFSETS.decode({"probe": bad})


def test_load_evidence_can_be_removed_after_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "saved.json"
    save_snapshot(_snap(4), path)
    loaded = load_snapshot(path)
    assert loaded.elf and loaded.elf.rdi_load32_offsets == {"read": 4}
    loaded.elf.rdi_load32_offsets = None
    save_snapshot(loaded, path)
    assert "elf_rdi_load32_offsets" not in path.read_text(encoding="utf-8")
    older = load_snapshot(path)
    assert older.elf and older.elf.rdi_load32_offsets is None
    assert build_config_sensitive_changes(older, _snap(2)) == []
