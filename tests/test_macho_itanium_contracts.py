# SPDX-License-Identifier: Apache-2.0
"""Mach-O export evidence for Itanium class contracts."""

import pytest

from abicheck.checker import ChangeKind, compare
from abicheck.compare.base_change_layout import grade_base_changes
from abicheck.compare.base_class_diff import diff_bases
from abicheck.model import AbiSnapshot, Fact, RecordType
from abicheck.model.export_read import ExportReadState
from abicheck.model.macho_facts import MachoExport, MachoMetadata, MachoSymbolType
from tests.test_pe_covariant import _dll


def _image(exports: list[MachoExport], gap: str) -> MachoMetadata:
    return MachoMetadata(
        cpu_type="ARM64",
        exports=exports,
        export_read=ExportReadState.PARTIAL
        if gap == "partial"
        else ExportReadState.COMPLETE,
    )


def _override(derived: bool, gap: str) -> AbiSnapshot:
    # Same Itanium declarations as the DLL fixture, independent Mach-O exports.
    declarations = _dll("Node *" if derived else "Leaf *", 8).declarations
    exports = [MachoExport(f.mangled) for f in declarations.functions]
    if gap != "table":
        exports.append(MachoExport("_ZTV4Node", is_data=True))
    if derived:
        offset = 16 if gap == "offset" else 8
        kind = (
            MachoSymbolType.REEXPORT if gap == "reexport" else MachoSymbolType.EXPORTED
        )
        exports.append(MachoExport(f"_ZTch0_h{offset}_N4Node5cloneEv", sym_type=kind))
    snap = AbiSnapshot(library="tree.dylib", version="1", macho=_image(exports, gap))
    snap.declarations.functions = declarations.functions
    snap.declarations.types = declarations.types
    return snap


@pytest.mark.parametrize("gap", ["", "table", "partial", "reexport", "offset"])
def test_fixed_adjustment_needs_local_thunk_and_matching_offset(gap: str) -> None:
    result = compare(_override(False, gap), _override(True, gap))
    findings = [c for c in result.changes if c.kind == ChangeKind.TYPE_VTABLE_CHANGED]
    assert [f.symbol for f in findings] == ([] if gap else ["Node"])


def _derived(access: str, gap: str) -> AbiSnapshot:
    exports = [MachoExport("_ZTI1D", is_data=True)]
    if gap != "table":
        kind = (
            MachoSymbolType.REEXPORT if gap == "reexport" else MachoSymbolType.EXPORTED
        )
        exports.append(MachoExport("_ZTV1D", is_data=True, sym_type=kind))
    snap = AbiSnapshot(library="tree.dylib", version="1", macho=_image(exports, gap))
    snap.declarations.types = [
        RecordType(
            "D",
            "struct",
            bases=["B"],
            virtual_bases=[],
            base_access_fact=Fact.present({"B": access}),
        )
    ]
    return snap


@pytest.mark.parametrize("gap", ["", "table", "partial", "reexport"])
def test_base_access_needs_the_same_local_exported_rtti_and_table(gap: str) -> None:
    old, new = _derived("public", gap), _derived("private", gap)
    changes = diff_bases("D", old.declarations.types[0], new.declarations.types[0])
    found = grade_base_changes(changes, old, new)
    assert [
        f.symbol for f in found if f.kind == ChangeKind.RTTI_INHERITANCE_CHANGED
    ] == ([] if gap else ["_ZTI1D"])
