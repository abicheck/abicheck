"""Check GCC index entries and independent DWARF schedule rebuilds."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_dwarf_indexes import Profile, minimum_cover
from abiforge.run.compiler_dwarf_indexes import replay


def test_dwarf_index_model_distinguishes_selected_and_emitted_options():
    joint = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    assert len(joint) == len(artifacts) == 1000
    assert len(set(joint.values())) == 64
    assert len(set(artifacts.values())) == 39
    default = Profile(4, (), (), ())
    disabled = Profile(4, ("-ggnu-pubnames", "-gno-pubnames"), (), ())
    assert joint[default] != joint[disabled]
    assert artifacts[default] == artifacts[disabled]
    strict_dwarf2 = Profile(
        2, ("-gpubnames", "-ggnu-pubnames"), ("-gstrict-dwarf",), ("-gdescribe-dies",)
    )
    assert strict_dwarf2.index_kind == "gnu"
    assert strict_dwarf2.describe and not strict_dwarf2.emits_description
    assert strict_dwarf2.macro_section == ".debug_macinfo"
    assert Profile(5, (), ("-gstrict-dwarf",), ()).macro_section == ".debug_macro"


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_rebuild_dwarf_index_schedules_against_complete_domain(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm", "readelf")
    ):
        pytest.skip("requires native Linux x86-64 GCC and GNU binutils")
    full = replay(tmp_path / "full")
    compact = replay(tmp_path / "compiler schedule", compact=True)
    artifacts = replay(tmp_path / "artifact schedule", artifacts_only=True)
    assert full["certificate"] == compact["certificate"] == artifacts["certificate"]
    assert full["controls"] == compact["controls"] == artifacts["controls"]
    assert full["controls"]["original_client"] == 27
    assert [len(r["rows"]) for r in (full, compact, artifacts)] == [1000, 64, 39]
    cert = full["certificate"]
    for name, row in full["rows"].items():
        joint_rep = cert["profile_to_representative"][name]
        artifact_rep = cert["artifact_profile_to_representative"][name]
        assert row["observation"] == compact["rows"][joint_rep]["observation"], name
        assert (
            row["artifact_observation"]
            == artifacts["rows"][artifact_rep]["artifact_observation"]
        ), name
        assert row["observation"]["client"] == {"original": 27, "swapped": 72}
        assert row["observation"]["checker"]["verdict"] == "BREAKING"
    observations = [
        row["observation"]["original"]["linked"] for row in full["rows"].values()
    ]
    assert Counter(
        row["index_entries"].get("read_index_packet", (None, None))[1]
        for row in observations
    ) == {None: 400, "": 300, "g,function": 300}
    assert sum(bool(row["descriptions"]) for row in observations) == 360
    assert sum(".debug_macinfo" in row["sections"] for row in observations) == 300
    selected = full["rows"]["dwarf2---ggnu-pubnames---gstrict-dwarf---gdescribe-dies"]
    report = selected["observation"]
    assert report["compiler_settings"]["-gdescribe-dies"] == "[enabled]"
    assert report["swapped"]["linked"]["descriptions"] == []
    offsets = report["swapped"]["linked"]["die_offsets"]
    assert report["swapped"]["linked"]["index_entries"] == {
        "DebugIndexPacket": (offsets["DebugIndexPacket"], "g,type"),
        "read_index_packet": (offsets["read_index_packet"], "g,function"),
    }
    public = full["controls"]["public_comparisons"]
    assert public["standard_to_gnu"] == {
        "exit": 0,
        "verdict": "NO_CHANGE",
        "changes": [],
    }
    for case in ("gnu_layout_change", "strict_layout_change"):
        assert public[case]["exit"] == 4
        assert public[case]["changes"].count("type_field_offset_changed") == 2
