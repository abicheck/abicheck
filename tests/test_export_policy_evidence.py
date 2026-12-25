"""A changed export policy is no risk once its result was compared.

``link_export_policy_changed`` explains export changes (ADR-029 D9); it stood as
a RISK of its own even when both export tables were read, the state in which
every export it moved is already a finding. The rule may fire only in that
state: the cases enumerate which of its inputs is missing.
"""

from __future__ import annotations

import itertools

import pytest

from abicheck.buildsource.build_evidence import (
    BuildEvidence,
    BuildOption,
    CompileUnit,
    Target,
    TargetKind,
)
from abicheck.buildsource.evidence_report import resolve_side_pack
from abicheck.buildsource.pack import BuildSourcePack
from abicheck.buildsource.pack_io import write
from abicheck.buildsource.target_scope import attribute_pack
from abicheck.checker_policy import Verdict
from abicheck.model import AbiSnapshot
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.elf_facts import ElfMetadata
from abicheck.model.export_read import ExportReadState
from abicheck.policy.export_policy_evidence import (
    EXPORTS_COMPARED_RULE,
    settle_export_policy_changes,
)


def _snapshot(read: ExportReadState | None, attributed: bool) -> AbiSnapshot:
    snap = AbiSnapshot(library="libx.so", version="1")
    if read is not None:
        snap.elf = ElfMetadata(export_read=read)
    pack = BuildSourcePack.empty("mem")
    pack.build_evidence = BuildEvidence(
        library_targets=["target://x"] if attributed else []
    )
    snap.build_source = pack
    return snap


def _finding(kind: ChangeKind = ChangeKind.LINK_EXPORT_POLICY_CHANGED) -> Change:
    return Change(kind=kind, symbol="link://libx.so", description="policy")


SIDES = list(
    itertools.product(
        (ExportReadState.COMPLETE, ExportReadState.PARTIAL, None), (True, False)
    )
)


@pytest.mark.parametrize(("old", "new"), list(itertools.product(SIDES, SIDES)))
def test_the_finding_is_settled_only_when_both_results_were_read(old, new) -> None:
    change = _finding()
    out = settle_export_policy_changes([change], _snapshot(*old), _snapshot(*new))
    assert out == [change]  # annotated, never removed (ADR-067)
    known = (ExportReadState.COMPLETE, True)
    if old == known and new == known:
        assert change.effective_verdict is Verdict.COMPATIBLE
        assert change.modulation_rule == EXPORTS_COMPARED_RULE
        assert change.modulation_reason
    else:
        assert change.effective_verdict is None


def test_an_export_finding_and_an_earlier_decision_are_left_alone() -> None:
    removed = _finding(ChangeKind.FUNC_REMOVED)
    decided = _finding()
    decided.effective_verdict = Verdict.BREAKING
    side = _snapshot(ExportReadState.COMPLETE, True)
    settle_export_policy_changes([removed, decided], side, side)
    assert removed.effective_verdict is None
    assert decided.effective_verdict is Verdict.BREAKING


# --- evidence given beside the snapshot ----------------------------------------


@pytest.mark.parametrize(
    ("outputs", "attributed"),
    [
        ({"a": "out/libx.so"}, ["a"]),
        ({"a": "out/libx.so", "b": "out/liby.so"}, ["a"]),
        ({"a": "out/libx.so.1.2", "b": "tests/t.so"}, ["a"]),
        ({"b": "out/liby.so"}, []),
        # Two targets write the file: which one was analyzed is not known.
        ({"a": "o1/libx.so", "b": "o2/libx.so"}, []),
    ],
)
@pytest.mark.parametrize("flag", ["build_info", "sources", "both"])
def test_a_pack_given_to_compare_names_the_analyzed_target(
    tmp_path, outputs, attributed, flag
) -> None:
    """A dump marks the target it analyzed; evidence passed to ``compare`` must
    carry the same mark, or every rule scoped to the library is off."""
    pack = BuildSourcePack.empty(tmp_path / "pack")
    pack.build_evidence = BuildEvidence(
        targets=[
            Target(id=i, name=i, kind=TargetKind.SHARED_LIBRARY, outputs=[o])
            for i, o in outputs.items()
        ],
        compile_units=[
            CompileUnit(id=f"cu://{i}", source=f"{i}.c", target_id=i) for i in outputs
        ],
    )
    write(pack)
    snap = AbiSnapshot(library="libx.so", version="1", elf=ElfMetadata())
    side = resolve_side_pack(
        tmp_path / "pack" if flag != "sources" else None,
        tmp_path / "pack" if flag != "build_info" else None,
        snap,
    )
    assert side is not None and side.build_evidence is not None
    assert side.build_evidence.library_targets == attributed


def test_marking_leaves_the_snapshot_evidence_it_borrows_alone(tmp_path) -> None:
    """A sources-only pack takes its build layer from the snapshot's own pack."""
    embedded = BuildSourcePack.empty("mem")
    embedded.build_evidence = BuildEvidence(
        targets=[
            Target(id=i, name=i, kind=TargetKind.SHARED_LIBRARY, outputs=[f"lib{i}.so"])
            for i in ("x", "y")
        ],
        compile_units=[
            CompileUnit(id="cu://x", source="x.c", target_id="x", argv=["cc", "x.c"]),
            CompileUnit(
                id="cu://y", source="y.c", target_id="y", argv=["cc", "-fexceptions"]
            ),
        ],
        build_options=[BuildOption(key="exceptions", value="-fexceptions")],
    )
    before = embedded.build_evidence.to_dict()
    snap = AbiSnapshot(library="libx.so", version="1", elf=ElfMetadata())
    snap.build_source = embedded
    write(BuildSourcePack.empty(tmp_path / "pack"))
    side = resolve_side_pack(None, tmp_path / "pack", snap)
    assert side is not None and side.build_evidence is not None
    assert side.build_evidence.library_targets == ["x"]
    assert embedded.build_evidence.to_dict() == before


def test_evidence_that_already_names_its_target_is_not_judged_again() -> None:
    pack = BuildSourcePack.empty("mem")
    pack.build_evidence = BuildEvidence(
        targets=[
            Target(id=i, name=i, kind=TargetKind.SHARED_LIBRARY, outputs=["libx.so"])
            for i in ("a", "b")
        ],
        library_targets=["a"],
    )
    snap = AbiSnapshot(library="libx.so", version="1", elf=ElfMetadata())
    assert attribute_pack(pack, snap) is pack
    assert pack.build_evidence.library_targets == ["a"]
    assert attribute_pack(None, snap) is None
