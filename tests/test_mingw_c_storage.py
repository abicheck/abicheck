# SPDX-License-Identifier: Apache-2.0
"""An unchanged PE or Mach-O export name alone proves neither size nor call ABI."""

from __future__ import annotations

import pytest

from abicheck.compare.preserved_signature import record_preserved_calls
from abicheck.compare.variable_removed_export_kept import same_defined_data
from abicheck.model import AbiSnapshot, Function, Param
from abicheck.model.abi_fundamental import AbiFundamental, FundamentalEncoding
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.dwarf_facts import (
    DwarfFunctionSignature,
    DwarfMetadata,
    DwarfParameterSignature,
    DwarfVariableSignature,
)
from abicheck.model.export_read import ExportReadState
from abicheck.model.fact import Fact
from abicheck.model.pe_facts import PeExport, PeMetadata, PeSymbolType


def _side(
    result: str, *, size: int = 4, forward: str = "", param: str = "int"
) -> AbiSnapshot:
    pe = PeMetadata(
        machine="IMAGE_FILE_MACHINE_AMD64",
        export_read=ExportReadState.COMPLETE,
        exports=[
            PeExport("v", 1, PeSymbolType.DATA, forward),
            PeExport("f", 2, PeSymbolType.EXPORTED, forward),
            PeExport("a", 3, PeSymbolType.DATA, forward),
        ],
    )
    integer = Fact.present(AbiFundamental(FundamentalEncoding.SIGNED, size, size))
    layout = DwarfMetadata(
        has_dwarf=True,
        base_types={"int": size},
        variable_signatures={
            "v": DwarfVariableSignature("v", "int", False, None, integer),
            "a": DwarfVariableSignature("a", "int[4]", False, None, None),
        },
        function_signatures={
            "f": DwarfFunctionSignature(
                "f", result, 0, (DwarfParameterSignature("x", param, 0),), False, False
            )
        },
    )
    fn = Function(
        name="f",
        mangled="f",
        return_type=result,
        params=[Param(name="x", type="int")],
        is_variadic=False,
        contract_attributes=[],
        binary_exported_fact=Fact.present(True),
        declared_in_headers_fact=Fact.present(True),
    )
    return AbiSnapshot(
        library="test.dll",
        version="1",
        platform="pe",
        language_profile="c",
        pe=pe,
        functions=[fn],
        from_headers=True,
        dwarf=layout,
        ast_toolchain={"target_triple_effective": "x86_64-w64-mingw32"},
    )


@pytest.mark.parametrize(
    "size,forward,kept", [(4, "", True), (8, "", False), (4, "other.v", False)]
)
def test_direct_data_requires_equal_definitions(
    size: int, forward: str, kept: bool
) -> None:
    old, new = _side("void"), _side("void", size=size, forward=forward)
    assert same_defined_data(old, new, "v") is kept
    assert same_defined_data(old, new, "a", array="int[4]") is kept
    assert not same_defined_data(old, new, "a", array="int[3]")
    assert not same_defined_data(old, new, "missing")


@pytest.mark.parametrize(
    "result,param,kept",
    [("int", "int", True), ("Big", "int", False), ("int", "float", False)],
)
def test_win64_status_needs_matching_calls(result: str, param: str, kept: bool) -> None:
    change = Change(
        kind=ChangeKind.FUNC_RETURN_CHANGED, symbol="f", description="result"
    )
    record_preserved_calls([change], _side("void"), _side(result, param=param))
    assert (change.binary_preserved is True) is kept


def _darwin(result: str, *, param: str = "int", size: int = 4) -> AbiSnapshot:
    from abicheck.model.macho_facts import MachoExport, MachoMetadata

    side = _side(result, size=size, param=param)
    side.platform = "macho"
    side.pe = None
    side.macho = MachoMetadata(
        cpu_type="ARM64",
        filetype="MH_DYLIB",
        export_read=ExportReadState.COMPLETE,
        exports=[
            MachoExport("f"),
            MachoExport("v", is_data=True),
            MachoExport("a", is_data=True),
        ],
        data_export_groups=(("a",), ("v",)),
    )
    side.ast_toolchain = {"target_triple_effective": "arm64-apple-darwin24.1.0"}
    return side


def test_darwin_storage_requires_direct_measured_data() -> None:
    old, new = _darwin("void"), _darwin("void")
    assert same_defined_data(old, new, "v")
    assert same_defined_data(old, new, "a", array="int[4]")
    assert not same_defined_data(old, new, "a", array="int[3]")
    assert not same_defined_data(old, _darwin("void", size=8), "v")
    assert not same_defined_data(old, _side("void"), "v")
    assert new.macho
    new = _darwin("void")
    assert new.macho
    new.macho.data_export_groups = None
    assert not same_defined_data(old, new, "v")
    assert not same_defined_data(old, new, "a", array="int[4]")


@pytest.mark.parametrize(
    "result,param,kept",
    [("int", "int", True), ("Big", "int", False), ("int", "float", False)],
)
def test_darwin_status_needs_matching_calls_and_target(
    result: str, param: str, kept: bool
) -> None:
    old, new = _darwin("void"), _darwin(result, param=param)
    for expected in (kept, False):
        change = Change(
            kind=ChangeKind.FUNC_RETURN_CHANGED, symbol="f", description="result"
        )
        record_preserved_calls([change], old, new)
        assert (change.binary_preserved is True) is expected
        new.ast_toolchain = {"target_triple_effective": "x86_64-apple-darwin"}


def test_stripped_darwin_contract_separates_declaration_and_storage() -> None:
    from abicheck.compare.variable_removed_export_kept import (
        grade_variable_removed_export_kept,
    )
    from abicheck.model import Variable
    from abicheck.model.change_catalog.registry import Verdict

    old, new = _darwin("void"), _darwin("int")
    old.declarations.variables = [
        Variable(
            "v",
            "v",
            "int",
            declared_in_headers_fact=Fact.present(True),
            binary_exported_fact=Fact.present(True),
        )
    ]
    for side in (old, new):
        side.declarations.debug_layout = None
    lost = Change(kind=ChangeKind.VAR_REMOVED, symbol="v", description="declaration")
    grade_variable_removed_export_kept([lost], old, new)
    assert lost.effective_verdict is Verdict.API_BREAK
    assert "unverified" in (lost.modulation_reason or "")
    assert not same_defined_data(old, new, "v")

    status = Change(
        kind=ChangeKind.FUNC_RETURN_CHANGED, symbol="f", description="result"
    )
    record_preserved_calls([status], old, new)
    assert status.binary_preserved
    assert new.macho
    new.macho.export_map["v"].is_weak = True
    new.macho.export_map["f"].is_weak = True
    unknown = Change(kind=ChangeKind.VAR_REMOVED, symbol="v", description="declaration")
    grade_variable_removed_export_kept([unknown], old, new)
    assert unknown.effective_verdict is None
    refused = Change(
        kind=ChangeKind.FUNC_RETURN_CHANGED, symbol="f", description="result"
    )
    record_preserved_calls([refused], old, new)
    assert not refused.binary_preserved


def test_darwin_size_counterexample_cannot_use_the_header_only_grade() -> None:
    from abicheck.compare.variable_removed_export_kept import (
        grade_variable_removed_export_kept,
    )
    from abicheck.model import Variable

    old, new = _darwin("void", size=8), _darwin("void", size=4)
    old.declarations.variables = [
        Variable(
            "v",
            "v",
            "int",
            declared_in_headers_fact=Fact.present(True),
            binary_exported_fact=Fact.present(True),
        )
    ]
    lost = Change(kind=ChangeKind.VAR_REMOVED, symbol="v", description="declaration")
    grade_variable_removed_export_kept([lost], old, new)
    assert lost.effective_verdict is None


def test_darwin_reduced_alignment_blocks_storage_proof() -> None:
    from dataclasses import replace

    old, new = _darwin("void"), _darwin("void")
    for side, bits in ((old, 128), (new, 32)):
        layout = side.declarations.debug_layout
        assert layout and layout.variable_signatures
        layout.variable_signatures["v"] = replace(
            layout.variable_signatures["v"], alignment_bits_fact=Fact.present(bits)
        )
    assert not same_defined_data(old, new, "v")
