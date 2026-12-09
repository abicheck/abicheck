"""Verify independently rebuilt constant-merging schedules against the full grid."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_merge_constants import MergePolicy, Profile, minimum_cover
from abiforge.run.compiler_merge_constants import replay


def test_constant_merge_model_preserves_sections_and_literal_precedence():
    joint = minimum_cover()
    linked = minimum_cover(linked_only=True)
    assert len(joint) == len(linked) == 255
    assert len(set(joint.values())) == 15 and len(set(linked.values())) == 9
    combined = Profile("-O2", ("-fmerge-all-constants",), ())
    separate = Profile("-O2", ("-fmerge-all-constants",), ("-fdata-sections",))
    assert combined.merge_policy == MergePolicy.ALL
    assert separate.merge_policy == MergePolicy.LITERALS
    assert joint[separate] != linked[separate]
    assert (
        Profile(
            "-O2", ("-fmerge-all-constants", "-fno-merge-all-constants"), ()
        ).client_exit
        == 40
    )


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_constant_merge_full_reference_matches_both_independent_schedules(
    tmp_path: Path,
):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm")
    ):
        pytest.skip("requires GCC and GNU binutils on Linux x86-64")
    full = replay(tmp_path / "full")
    compact = replay(tmp_path / "joint schedule", compact=True)
    linked = replay(tmp_path / "linked schedule", linked_only=True)
    assert full["certificate"] == compact["certificate"] == linked["certificate"]
    assert (
        full["controls"]
        == compact["controls"]
        == linked["controls"]
        == {"unmerged": 40, "all": 43}
    )
    assert [len(report["rows"]) for report in (full, compact, linked)] == [255, 15, 9]
    for name, rep in full["certificate"]["profile_to_representative"].items():
        assert (
            full["rows"][name]["observation"] == compact["rows"][rep]["observation"]
        ), name
    for name, rep in full["certificate"]["linked_profile_to_representative"].items():
        assert (
            full["rows"][name]["observation"]["linked"]
            == linked["rows"][rep]["observation"]["linked"]
        ), name

    rows = full["rows"]
    merged = rows["-O2---fmerge-all-constants--default"]["observation"]
    split = rows["-O2---fmerge-all-constants---fdata-sections"]["observation"]
    assert (
        merged["objects"]["left"]["named_objects"]["_ZL5named"][0]["section"]["name"]
        == ".rodata.cst16"
    )
    assert (
        split["objects"]["left"]["named_objects"]["_ZL5named"][0]["section"]["name"]
        == ".rodata._ZL5named"
    )
    assert (
        merged["linked"]["named_addresses"][0] == merged["linked"]["named_addresses"][1]
    )
    assert (
        split["linked"]["named_addresses"][0] != split["linked"]["named_addresses"][1]
    )
    assert merged["linked"]["literal_copies"] == split["linked"]["literal_copies"] == 1
    assert Counter(
        row["observation"]["linked"]["client_exit"] for row in rows.values()
    ) == {
        40: 125,
        41: 94,
        43: 36,
    }
    assert merged["linked"]["checker"]["unmerged"]["verdict"] == "NO_CHANGE"
