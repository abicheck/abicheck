# SPDX-License-Identifier: Apache-2.0
"""Itanium 2.5.2 on MinGW. A primary override gets its own result entry."""

from __future__ import annotations

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.model import AbiSnapshot, Function, RecordType
from abicheck.model.export_read import ExportReadState
from abicheck.model.pe_facts import PeExport, PeMetadata, PeSymbolType

_OVERRIDE = "_ZN4Node5cloneEv"
_PARENT = "_ZN4Root5cloneEv"


def _dll(result: str, offset: int, *, thunk: str = "", gap: str = "") -> AbiSnapshot:
    functions = [
        Function(name="clone", mangled=_PARENT, return_type="Leaf *", is_virtual=True),
        Function(name="clone", mangled=_OVERRIDE, return_type=result, is_virtual=True),
    ]
    exports = [PeExport(f.mangled) for f in functions]
    if gap != "vtable":
        exports.append(PeExport("_ZTV4Node", sym_type=PeSymbolType.DATA))
    if thunk:
        exports.append(
            PeExport(thunk, forwarder="alias.f" if gap == "forwarded" else "")
        )
    return AbiSnapshot(
        library="tree.dll",
        version="1",
        platform="pe",
        functions=functions,
        types=[
            RecordType(name="Root", kind="class", vtable=[_PARENT]),
            RecordType(name="Leaf", kind="class"),
            RecordType(
                name="Node",
                kind="class",
                bases=["Root", "Leaf"],
                base_offsets={"Root": 0, "Leaf": offset * 8},
                virtual_bases=["Leaf"] if gap == "virtual" else [],
                vtable=[_OVERRIDE],
            ),
        ],
        pe=PeMetadata(
            machine="IMAGE_FILE_MACHINE_AMD64",
            exports=exports,
            export_read=ExportReadState.PARTIAL
            if gap == "partial"
            else ExportReadState.COMPLETE,
        ),
    )


@pytest.mark.parametrize("offset", [8, 16, 32])
def test_mingw_primary_override_gets_direct_result_slot(offset):
    old = _dll("Leaf *", offset)
    thunk = f"_ZTch0_h{offset}_N4Node5cloneEv"
    changed = _dll("Node *", offset, thunk=thunk)
    report = compare(old, changed)
    assert report.verdict == Verdict.BREAKING
    entries = [c for c in report.changes if c.kind == ChangeKind.TYPE_VTABLE_CHANGED]
    assert [(c.symbol, c.old_value, c.new_value) for c in entries] == [
        ("Node", _OVERRIDE, f"{thunk}, {_OVERRIDE}")
    ]
    assert f"+{offset} bytes" in entries[0].description


@pytest.mark.parametrize(
    "gap",
    [
        "partial",
        "vtable",
        "virtual",
        "forwarded",
        "previously-forwarded",
        "offset",
        "target",
        "receiver",
        "export-only",
    ],
)
def test_thunk_export_alone_cannot_prove_a_new_entry(gap):
    result = "Node *"
    old_result = result if gap == "export-only" else "Leaf *"
    old = _dll(old_result, 8, gap=gap)
    thunk = {
        "offset": "_ZTch0_h16_N4Node5cloneEv",
        "target": "_ZTch0_h8_N4Node5otherEv",
        "receiver": "_ZTchn8_h8_N4Node5cloneEv",
    }.get(gap, "_ZTch0_h8_N4Node5cloneEv")
    if gap == "previously-forwarded":
        old = _dll(old_result, 8, thunk=thunk, gap="forwarded")
    changed = _dll(result, 8, thunk=thunk, gap=gap)
    report = compare(old, changed)
    assert all(c.kind != ChangeKind.TYPE_VTABLE_CHANGED for c in report.changes)
