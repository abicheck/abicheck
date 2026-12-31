# SPDX-License-Identifier: Apache-2.0
"""An unchanged PE export name alone proves neither size nor call ABI."""

from __future__ import annotations

import pytest

from abicheck.compare.preserved_signature import record_preserved_calls
from abicheck.compare.variable_removed_export_kept import same_pe_data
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
    assert same_pe_data(old, new, "v") is kept
    assert same_pe_data(old, new, "a", array="int[4]") is kept
    assert not same_pe_data(old, new, "a", array="int[3]")
    assert not same_pe_data(old, new, "missing")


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
