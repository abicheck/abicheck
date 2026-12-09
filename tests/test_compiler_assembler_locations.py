"""Verify GCC assembler line and view routing against independent schedules."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_assembler_locations import (
    LOC_OPTIONS,
    LOCVIEW_OPTIONS,
    Profile,
    minimum_cover,
)
from abiforge.model.compiler_location_views import VIEW_OPTIONS
from abiforge.run.compiler_assembler_locations import replay


def test_assembler_model_respects_both_support_flags_and_last_view_format():
    ordinary, _, inline = VIEW_OPTIONS
    rejected = Profile("-O2", 5, LOC_OPTIONS, (), (inline, ordinary))
    inline_rejection = Profile("-O2", 5, LOC_OPTIONS, (), (ordinary, inline))
    restored_directives = Profile("-O2", 5, LOC_OPTIONS[::-1], (), (inline,))
    generated_lines = Profile("-O2", 5, LOC_OPTIONS, LOCVIEW_OPTIONS, (inline,))
    assert rejected.assembler_rejects and not rejected.inline_views
    assert inline_rejection.assembler_rejects and inline_rejection.inline_views
    assert (
        restored_directives.assembler_writes_lines
        and not restored_directives.assembler_rejects
    )
    assert (
        not generated_lines.assembler_writes_lines
        and not generated_lines.assembler_rejects
    )
    joint = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    assert len(joint) == len(artifacts) == 1000
    assert len(set(joint.values())) == 92
    assert len(set(artifacts.values())) == 21
    assert artifacts[rejected] != artifacts[inline_rejection]
    assert artifacts[restored_directives] != artifacts[generated_lines]


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_assembler_location_schedules_against_full_grid(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "as", "nm", "readelf")
    ):
        pytest.skip("requires native Linux x86-64 GCC and GNU binutils")
    full = replay(tmp_path / "reference")
    compact = replay(tmp_path / "compiler schedule", compact=True)
    artifacts = replay(tmp_path / "artifact schedule", artifacts_only=True)
    assert [len(r["rows"]) for r in (full, compact, artifacts)] == [1000, 92, 21]
    assert full["certificate"] == compact["certificate"] == artifacts["certificate"]
    assert full["controls"] == compact["controls"] == artifacts["controls"]
    assert full["controls"]["original_client"] == 147
    certificate = full["certificate"]
    counts: Counter[tuple[int, bool]] = Counter()
    for name, row in full["rows"].items():
        joint_rep = certificate["profile_to_representative"][name]
        artifact_rep = certificate["artifact_profile_to_representative"][name]
        joint = row["observation"]
        artifact = row["artifact_observation"]
        assert joint == compact["rows"][joint_rep]["observation"], name
        assert artifact == artifacts["rows"][artifact_rep]["artifact_observation"], name
        original, swapped = artifact["original"], artifact["swapped"]
        assert original["assembler_exit"] == swapped["assembler_exit"], name
        warnings = joint["compiler_diagnostics"]
        assert warnings["original"] == warnings["swapped"], name
        counts[original["assembler_exit"], bool(warnings["original"])] += 1
        if original["assembler_exit"]:
            assert artifact["checker"] is artifact["client"] is None, name
            for provider in (original, swapped):
                assert provider["object"] is provider["linked"] is None, name
                assert provider["loc_directives"] == 0, name
                assert provider["symbolic_view_operands"] == 11, name
                assert provider["assembler_diagnostics"][1].endswith(
                    "undefined symbol: .LVU3"
                ), name
        else:
            assert artifact["client"] == {"original": 147, "swapped": 144}, name
            assert artifact["checker"]["verdict"] == "BREAKING", name
    assert counts == {(0, False): 796, (0, True): 132, (1, False): 54, (1, True): 18}

    ordinary, _, inline = VIEW_OPTIONS
    default = Profile("-O2", 5, (), (), ()).name
    software = Profile(
        "-O2", 5, (LOC_OPTIONS[1],), (LOCVIEW_OPTIONS[1],), (inline,)
    ).name
    fallback = Profile("-O2", 4, (), (), (inline,)).name
    separate = Profile("-O2", 4, (), (), (ordinary,)).name
    delegated_lines = full["rows"][default]["artifact_observation"]["original"]
    compiler_lines = full["rows"][software]["artifact_observation"]["original"]
    assert delegated_lines["loc_view_directives"] == 22
    assert delegated_lines["linked"]["separate_view_pairs"] == 6
    assert compiler_lines["loc_view_directives"] == 0
    assert compiler_lines["linked"]["line_table_version"] == 5
    assert compiler_lines["linked"]["inline_view_pairs"] == 6
    assert (
        full["rows"][fallback]["artifact_observation"]
        == full["rows"][separate]["artifact_observation"]
    )
    assert full["rows"][fallback]["observation"]["compiler_diagnostics"]["original"]

    public = full["controls"]["public_comparisons"]
    assert public["line_table_owner_same_layout"] == {
        "exit": 0,
        "verdict": "NO_CHANGE",
        "changes": [],
    }
    breaking = public["compiler_generated_lines_layout_change"]
    assert (breaking["verdict"], breaking["exit"]) == ("BREAKING", 4)
    assert breaking["changes"].count("type_field_offset_changed") == 2
