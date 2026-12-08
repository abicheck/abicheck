"""Verify GCC stack-option schedules with an independently aligned client."""

from __future__ import annotations

import platform
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.model.compiler_stack_options import (
    INCOMING,
    PREFERRED,
    PROFILES,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_stack_options import replay
from abiforge.run.single_factors import run


def test_stack_schedule_preserves_option_order_and_implicit_incoming_guarantees():
    assert len(PROFILES) == len(set(PROFILES)) == 914
    joint, artifacts = minimum_cover(), minimum_cover(artifacts_only=True)
    assert len(set(joint.values())) == 78
    assert len(set(artifacts.values())) == 25
    realign = Profile(realign=("-mno-stackrealign", "-mstackrealign"))
    explicit = Profile(realign=("-mstackrealign",), incoming=(f"{INCOMING}4",))
    assert realign.realign_enabled
    assert joint[realign] != joint[explicit]
    assert artifacts[realign] != artifacts[Profile()]
    assert artifacts[explicit] == artifacts[Profile()]
    assert not Profile(red_zone=("-mred-zone", "-mno-red-zone")).red_zone_enabled
    assert Profile(preferred=(f"{PREFERRED}5", f"{PREFERRED}3")).preferred_bits == 3


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_stack_option_schedules_match_the_complete_grid(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("as", "ld.bfd", "nm", "objdump")
    ):
        pytest.skip("requires Linux x86-64 and GNU binutils")
    for candidate in ("g++", "g++-14"):
        cc = which(candidate)
        if cc and run([cc, "-dumpfullversion"], None).stdout.strip() == GCC_VERSION:
            break
    else:
        pytest.skip(f"requires GCC {GCC_VERSION}")
    reference = replay(tmp_path / "reference grid", cc)
    compact = replay(tmp_path / "compiler schedule", cc, compact=True)
    artifacts = replay(tmp_path / "artifact schedule", cc, artifacts_only=True)
    assert [len(r["rows"]) for r in (reference, compact, artifacts)] == [914, 78, 25]
    assert reference["controls"] == compact["controls"] == artifacts["controls"]
    assert (
        reference["certificate"] == compact["certificate"] == artifacts["certificate"]
    )
    cert = reference["certificate"]
    for profile in PROFILES:
        row = reference["rows"][profile.name]
        artifact = row["artifact_observation"]
        assert (
            row["observation"]
            == compact["rows"][cert["profile_to_representative"][profile.name]][
                "observation"
            ]
        ), profile.name
        assert (
            artifact
            == artifacts["rows"][
                cert["artifact_profile_to_representative"][profile.name]
            ]["artifact_observation"]
        ), profile.name
        assert artifact["checker"]["verdict"] == "BREAKING"
        before, after = artifact["client"]["original"], artifact["client"]["swapped"]
        assert (before["score"], after["score"]) == (24, 34)
        assert before["seventh_argument"] == after["seventh_argument"] == 17
        assert before["leaf"] == after["leaf"] == 16
        assert before["vector"] == after["vector"] == 49
        assert before["pre_call_rsp_mod_4096"] == after["pre_call_rsp_mod_4096"]
        assert before["pre_call_rsp_mod_4096"] % (1 << profile.preferred_bits) == 0

    def evidence(profile: Profile):
        return reference["rows"][profile.name]["artifact_observation"]

    baseline = evidence(Profile())
    no_red_zone = evidence(Profile(red_zone=("-mno-red-zone",)))
    realignment = evidence(Profile(realign=("-mstackrealign",)))
    assert baseline["original"]["object"]["frames"]["stack_leaf"] == {
        "stack_allocations": [],
        "stack_alignments": [],
        "references_below_rsp": 2,
    }
    assert no_red_zone["original"]["object"]["frames"]["stack_leaf"] == {
        "stack_allocations": [88],
        "stack_alignments": [],
        "references_below_rsp": 0,
    }
    assert realignment["original"]["object"]["frames"]["stack_vector"][
        "stack_alignments"
    ] == [16]
    assert (
        evidence(Profile(preferred=(f"{PREFERRED}12",)))["client"]["original"][
            "pre_call_rsp_mod_4096"
        ]
        == 0
    )

    controls = reference["controls"]
    assert set(controls["invalid_boundaries"]) == {
        f"{flag}{bound}" for flag in (PREFERRED, INCOMING) for bound in (2, 13)
    }
    assert all(
        result["exit"] == 1 for result in controls["invalid_boundaries"].values()
    )
    public = controls["public_comparisons"]
    for key in ("same_layout_without_red_zone", "same_layout_with_realignment"):
        assert public[key] == {"exit": 0, "verdict": "NO_CHANGE", "changes": []}
    breaking = public["reordered_layout_with_realignment"]
    assert (breaking["verdict"], breaking["exit"]) == ("BREAKING", 4)
    assert breaking["changes"].count("type_field_offset_changed") == 2
