# SPDX-License-Identifier: Apache-2.0
"""MinGW evidence, MSVC controls and the boundary of exported RTTI."""

import pytest

from abicheck.compare.base_change_layout import grade_base_changes
from abicheck.compare.base_class_diff import diff_bases
from abicheck.compare.mingw_abi import itanium_pair
from abicheck.compare.trivial_copy_use import grade_trivially_copyable_lost
from abicheck.diff_helpers import make_change
from abicheck.model import AbiSnapshot, Function, RecordType
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.change_catalog.registry import Verdict
from abicheck.model.export_read import ExportReadState
from abicheck.model.fact import Fact
from abicheck.model.pe_facts import PeExport, PeMetadata
from abicheck.policy.unused_private_members import _unlinkable


def _side(
    access: str = "public",
    *,
    target: str = "x86_64-w64-mingw32",
    exports: tuple[str, ...] = ("_Z1fv", "_ZTI1D", "_ZTV1D"),
    read: ExportReadState = ExportReadState.COMPLETE,
) -> AbiSnapshot:
    return AbiSnapshot(
        library="api.dll",
        version="1",
        platform="pe",
        from_headers=True,
        ast_toolchain={"target_triple_effective": target},
        functions=[Function(name="f", mangled="_Z1fv", return_type="int")],
        types=[
            RecordType(
                name="D",
                kind="struct",
                bases=["B"],
                virtual_bases=[],
                base_access_fact=Fact.present({"B": access}),
            )
        ],
        pe=PeMetadata(
            machine="IMAGE_FILE_MACHINE_AMD64",
            exports=[PeExport(name) for name in exports],
            export_read=read,
        ),
    )


def _assignment(old: AbiSnapshot, new: AbiSnapshot) -> Verdict | None:
    record = RecordType(
        name="T", kind="struct", trivial_for_calls=True, bases=[], virtual_bases=[]
    )
    change = make_change(ChangeKind.TRIVIALLY_COPYABLE_LOST, symbol="T", name="T")
    return grade_trivially_copyable_lost(
        change, (record, record), (old, new)
    ).effective_verdict


@pytest.mark.parametrize(
    "unknown",
    [
        _side(target="x86_64-pc-windows-msvc"),
        _side(target=""),
        _side(exports=("f",)),
        _side(exports=("_Z1gv",)),
        _side(exports=("_Z1fv", "?f@@YAHXZ")),
        _side(exports=("_Z1fv", "")),
        _side(read=ExportReadState.PARTIAL),
        _side(read=ExportReadState.UNRECORDED),
    ],
)
def test_weak_or_mixed_evidence_keeps_the_break(unknown: AbiSnapshot) -> None:
    known = _side()
    assert not itanium_pair(known, unknown)
    assert _assignment(unknown, known) is None
    assert _unlinkable(unknown, {"_Z1gv"}) == frozenset()


def test_a_forwarded_symbol_is_not_a_local_abi_witness() -> None:
    forwarded = _side()
    assert forwarded.pe is not None
    forwarded.pe.exports[0].forwarder = "helper._Z1fv"
    assert not itanium_pair(forwarded, _side())


def test_both_driver_spellings_and_exact_private_export_lookup() -> None:
    old, new = _side(), _side(target="x86_64-w64-windows-gnu")
    assert _assignment(old, new) is Verdict.COMPATIBLE_WITH_RISK
    assert _unlinkable(old, {"_Z1fv", "_Z1gv"}) == {"_Z1gv"}


def _kinds(old: AbiSnapshot, new: AbiSnapshot) -> set[ChangeKind]:
    changes = diff_bases("D", old.declarations.types[0], new.declarations.types[0])
    return {c.kind for c in grade_base_changes(changes, old, new)}


def test_rtti_requires_the_same_exported_class_and_loss_of_public_access() -> None:
    source = {ChangeKind.BASE_CLASS_ACCESS_NARROWED}
    assert _kinds(_side(), _side("private")) == source | {
        ChangeKind.RTTI_INHERITANCE_CHANGED
    }
    assert _kinds(_side("protected"), _side("private")) == source
    assert (
        _kinds(_side(), _side("private", exports=("_Z1fv", "_ZTI1B", "_ZTV1B")))
        == source
    )
    assert _kinds(_side(), _side("private", exports=("_Z1fv", "_ZTI1D"))) == source
    assert _kinds(_side("private"), _side()) == set()
