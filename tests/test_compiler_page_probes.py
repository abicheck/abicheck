"""Verify bounded GCC stack-check and stack-clash schedules against full replay."""

from __future__ import annotations

import platform
from itertools import product
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.model.compiler_page_probes import (
    CHECK,
    CLASH,
    GUARD,
    INTERVAL,
    NO_CLASH,
    PROFILES,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_page_probes import replay
from abiforge.run.single_factors import run


def test_page_probe_grid_and_projections():
    assert len(PROFILES) == len(set(PROFILES)) == 1108
    assert {
        Profile((*check, *clash, f"{INTERVAL}{step}", f"{GUARD}{guard}"))
        for check, clash, step, guard in product(
            [(), (f"{CHECK}=generic",), (f"{CHECK}=specific",)],
            [(), (CLASH,)],
            range(10, 17),
            range(12, 31),
        )
    } <= set(PROFILES)
    joint, artifacts = minimum_cover(), minimum_cover(artifacts_only=True)
    assert len(set(joint.values())) == 665
    assert len(set(artifacts.values())) == 17
    warned = Profile((CLASH, f"{CHECK}=generic"))
    assert warned.warns_about_check
    assert joint[warned] != joint[Profile((CLASH,))]
    assert artifacts[warned] == artifacts[Profile((CLASH,))]
    disabled = Profile((f"{CHECK}=generic", CLASH, NO_CLASH))
    assert not disabled.warns_about_check
    assert artifacts[disabled] == artifacts[Profile((f"{CHECK}=generic",))]
    guard14 = Profile((CLASH, f"{INTERVAL}16", f"{GUARD}14"))
    guard15 = Profile((CLASH, f"{INTERVAL}16", f"{GUARD}15"))
    assert guard14.clash_probe_step(16384) == guard15.clash_probe_step(16384) == 0
    assert artifacts[guard14] != artifacts[guard15]


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_page_probe_schedules_match_complete_reference(tmp_path: Path):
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
    assert [len(r["rows"]) for r in (reference, compact, artifacts)] == [1108, 665, 17]
    assert reference["controls"] == compact["controls"] == artifacts["controls"]
    assert (
        reference["certificate"] == compact["certificate"] == artifacts["certificate"]
    )
    certificate = reference["certificate"]
    warned_profiles = 0
    for profile in PROFILES:
        row = reference["rows"][profile.name]
        rep = certificate["profile_to_representative"][profile.name]
        art = certificate["artifact_profile_to_representative"][profile.name]
        assert row["observation"] == compact["rows"][rep]["observation"], profile.name
        assert (
            row["artifact_observation"]
            == artifacts["rows"][art]["artifact_observation"]
        ), profile.name
        warnings = row["observation"]["compiler_warnings"]
        assert warnings["original"] == warnings["swapped"]
        warned_profiles += bool(warnings["original"])
        artifact = row["artifact_observation"]
        assert artifact["checker"]["verdict"] == "BREAKING"
        assert artifact["client"] == {
            "original": {"score": 24, "page_results": [6, 7, 9, 6]},
            "swapped": {"score": 34, "page_results": [6, 7, 9, 6]},
        }
    assert warned_profiles == 351

    def pages(*flags: str):
        row = reference["rows"][Profile(flags).name]["artifact_observation"]["original"]
        return row["object"]["page_operations"]

    generic = pages(f"{CHECK}=generic")["page_frame"]
    specific = pages(f"{CHECK}=specific")["page_frame"]
    assert (generic["probe_write_instructions"], generic["uses_frame_pointer"]) == (
        3,
        True,
    )
    assert (specific["probe_write_instructions"], specific["uses_frame_pointer"]) == (
        2,
        False,
    )
    small_guard = pages(CLASH, f"{INTERVAL}16", f"{GUARD}14")
    medium_guard = pages(CLASH, f"{INTERVAL}16", f"{GUARD}15")
    assert small_guard["large_page_frame"] == medium_guard["large_page_frame"]
    for result in (small_guard, medium_guard):
        assert result["large_page_frame"]["stack_decrements"] == [65536, 65536, 8]
        assert result["page_frame"]["probe_write_instructions"] == 0
    assert small_guard["page_frame"]["first_instruction"].startswith("sub ")
    assert medium_guard["page_frame"]["first_instruction"].startswith("mov ")
    assert pages() == pages(CLASH, f"{INTERVAL}12", f"{GUARD}18")
    for check in ("generic", "specific"):
        flags = (CLASH, f"{CHECK}={check}")
        assert pages(*flags) == pages(*flags[::-1]) == pages(CLASH)
    controls = reference["controls"]
    assert set(controls["invalid_parameters"]) == {
        f"{INTERVAL}9",
        f"{INTERVAL}17",
        f"{GUARD}11",
        f"{GUARD}31",
    }
    public = controls["public_comparisons"]
    for key in (
        "same_layout_with_generic_checks",
        "same_layout_with_stack_clash_probes",
    ):
        assert public[key] == {"exit": 0, "verdict": "NO_CHANGE", "changes": []}
    breaking = public["reordered_layout_with_stack_clash_probes"]
    assert (breaking["exit"], breaking["verdict"]) == (4, "BREAKING")
    assert breaking["changes"].count("type_field_offset_changed") == 2
