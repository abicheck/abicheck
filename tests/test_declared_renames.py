# SPDX-License-Identifier: Apache-2.0
"""Evidence boundaries of declaration-backed ELF prefix matching."""

from __future__ import annotations

from itertools import product

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.diff_symbols import _diff_symbol_renames
from abicheck.model import AbiSnapshot, Function, Param
from abicheck.model.abi_fundamental import (
    AbiFundamental,
    FundamentalEncoding,
    Indirection,
)
from abicheck.model.elf_facts import (
    ElfMetadata,
    ElfSymbol,
    ElfVersionBinding,
    SymbolBinding,
    SymbolType,
)
from abicheck.model.export_read import ExportReadState
from abicheck.model.fact import Fact
from abicheck.model.header_parse_coverage import HEADER_PARSE_EXCLUDED_METADATA
from abicheck.policy.suppression.rules import Suppression, SuppressionList

_WORD = AbiFundamental(FundamentalEncoding.SIGNED, 4, 4)
_OTHER = AbiFundamental(FundamentalEncoding.UNSIGNED, 4, 4)


def _snap(*names: str) -> AbiSnapshot:
    funcs = [
        Function(
            name,
            name,
            "int",
            params=[Param("x", "int", type_abi_fact=Fact.present(_WORD))],
            is_extern_c=True,
            return_type_abi_fact=Fact.present(_WORD),
            is_variadic=False,
            contract_attributes=[],
            declared_in_headers_fact=Fact.present(True),
            binary_exported_fact=Fact.present(True),
            in_public_contract_fact=Fact.present(True),
            elf_binding=SymbolBinding.GLOBAL,
        )
        for name in names
    ]
    elf = ElfMetadata(
        machine="EM_X86_64",
        osabi="ELFOSABI_SYSV",
        ei_data="LSB",
        export_read=ExportReadState.COMPLETE,
        symbols=[
            ElfSymbol(
                name,
                size=44,
                version_binding=ElfVersionBinding.UNVERSIONED,
                code_hash=f"{i:032x}",
            )
            for i, name in enumerate(names, 1)
        ],
    )
    return AbiSnapshot("libtest.so", "1", functions=funcs, elf=elf, from_headers=True)


def _pairs(a: AbiSnapshot, b: AbiSnapshot) -> list[tuple[str | None, str | None]]:
    return [
        (c.old_value, c.new_value)
        for c in _diff_symbol_renames(a, b)
        if c.kind == ChangeKind.FUNC_LIKELY_RENAMED
    ]


class TestDeclaredRenameInvariants:
    def test_unique_on_both_sides_independent_of_order(self) -> None:
        """Every extra changed function shares the same int(int) signature."""
        for left, right in product(range(1, 4), repeat=2):
            for flip in (True, False):
                a = _snap("draw", *[f"old_{i}" for i in range(1, left)])
                b = _snap("api_draw", *[f"new_{i}" for i in range(1, right)])
                if flip:
                    a.elf.symbols.reverse()
                    b.declarations.functions.reverse()
                expected = [("draw", "api_draw")] if left == right == 1 else []
                assert _pairs(a, b) == expected

    @pytest.mark.parametrize("names", [("draw", "lib_draw"), ("paint", "gfx_paint")])
    def test_pair_is_additive_and_one_to_one(self, names: tuple[str, str]) -> None:
        old, new = names
        a = _snap(old, "prepare")
        b = _snap(new, f"{new.split('_')[0]}_prepare")
        for snap in (a, b):
            snap.declarations.functions[1].params.clear()
        result = compare(a, b)
        assert result.verdict == Verdict.BREAKING
        assert sorted(_pairs(a, b)) == sorted(
            [names, ("prepare", b.elf.symbols[1].name)]
        )
        kinds = {(c.kind, c.symbol) for c in result.changes}
        for before, after in _pairs(a, b):
            assert (ChangeKind.FUNC_REMOVED, before) in kinds
            assert (ChangeKind.FUNC_ADDED, after) in kinds
            assert (ChangeKind.FUNC_LIKELY_RENAMED, before) in kinds
        assert (
            sum(c.kind == ChangeKind.SYMBOL_RENAMED_BATCH for c in result.changes) == 1
        )

    @pytest.mark.parametrize("side", ["old", "new"])
    @pytest.mark.parametrize(
        "owner,field,value",
        [
            ("symbol", "code_hash", ""),
            ("symbol", "code_hash", "e" * 32),
            ("symbol", "size", 45),
            ("symbol", "version", "V1"),
            ("symbol", "version_binding", ElfVersionBinding.UNKNOWN),
            ("symbol", "is_default", False),
            ("symbol", "binding", SymbolBinding.WEAK),
            ("symbol", "sym_type", SymbolType.IFUNC),
            ("symbol", "visibility", "protected"),
            ("elf", "machine", "EM_AARCH64"),
            ("elf", "export_read", ExportReadState.PARTIAL),
            ("snapshot", "from_headers_inferred", True),
            (
                "snapshot",
                "ast_toolchain",
                {HEADER_PARSE_EXCLUDED_METADATA: '["bad.h"]'},
            ),
            ("function", "declared_in_headers_fact", Fact.not_collected()),
            ("function", "binary_exported_fact", Fact.present(False)),
            ("function", "in_public_contract_fact", Fact.present(False)),
            ("function", "is_extern_c", False),
            ("function", "is_variadic_fact", Fact.present(True)),
            ("function", "contract_attributes_fact", Fact.present(["noreturn"])),
            ("function", "return_type_abi_fact", Fact.present(_OTHER)),
            ("function", "return_type_abi_fact", Fact.partial(_WORD, "inferred")),
            ("param", "type_abi_fact", Fact.present(_OTHER)),
            ("param", "type_abi_fact", Fact.not_collected()),
            ("param", "type", "byte_count"),
        ],
    )
    def test_incomplete_or_disagreeing_evidence(
        self, side: str, owner: str, field: str, value: object
    ) -> None:
        a, b = _snap("draw"), _snap("lib_draw")
        snap = a if side == "old" else b
        fn = snap.declarations.functions[0]
        objects = {
            "snapshot": snap,
            "elf": snap.elf,
            "symbol": snap.elf.symbols[0],
            "function": fn,
            "param": fn.params[0],
        }
        setattr(objects[owner], field, value)
        assert _pairs(a, b) == []

    @pytest.mark.parametrize("size", [7, 8, 9])
    def test_small_function_floor(self, size: int) -> None:
        a, b = _snap("draw"), _snap("lib_draw")
        for snap in (a, b):
            snap.elf.symbols[0].size = size
        assert _pairs(a, b) == ([] if size == 7 else [("draw", "lib_draw")])

    def test_equal_indirect_slots_cannot_prove_matching_pointees(self) -> None:
        a, b = _snap("draw"), _snap("lib_draw")
        for snap in (a, b):
            p = snap.declarations.functions[0].params[0]
            p.type = "struct Object *"
            p.type_abi_fact = Fact.present(
                AbiFundamental(
                    FundamentalEncoding.UNSIGNED, 8, 8, indirection=Indirection.POINTER
                )
            )
        assert _pairs(a, b) == []

    @pytest.mark.parametrize("side", ["old", "new"])
    @pytest.mark.parametrize("same_code", [True, False])
    def test_alias_defeats_uniqueness(self, side: str, same_code: bool) -> None:
        a, b = _snap("draw"), _snap("lib_draw")
        symbols = (a if side == "old" else b).elf.symbols
        first = symbols[0]
        symbols.append(
            ElfSymbol("alias", size=first.size, code_hash=first.code_hash)
            if same_code
            else ElfSymbol(first.name, version="V1")
        )
        assert _pairs(a, b) == []

    def test_waiving_rename_does_not_waive_removal(self) -> None:
        suppression = SuppressionList(
            [Suppression(symbol="draw", change_kind="func_likely_renamed")]
        )
        result = compare(_snap("draw"), _snap("lib_draw"), suppression=suppression)
        assert [c.kind for c in result.suppressed_changes] == [
            ChangeKind.FUNC_LIKELY_RENAMED
        ]
        assert (ChangeKind.FUNC_REMOVED, "draw") in [
            (c.kind, c.symbol) for c in result.changes
        ]
        assert result.verdict == Verdict.BREAKING

    @pytest.mark.parametrize(
        "old,new",
        [
            ("draw", "withdraw"),
            ("get", "set"),
            ("draw", "drawer"),
            ("draw", "draw"),
            ("id", "lib_id"),
            ("get", "get_status"),
        ],
    )
    def test_same_code_and_signature_are_insufficient(self, old: str, new: str) -> None:
        assert _pairs(_snap(old), _snap(new)) == []

    def test_rename_needs_a_real_disappearance_and_arrival(self) -> None:
        for side in ("old", "new"):
            a, b = _snap("draw"), _snap("lib_draw")
            target, existing = (a, "lib_draw") if side == "old" else (b, "draw")
            target.elf.symbols.append(ElfSymbol(existing))
            assert _pairs(a, b) == []
