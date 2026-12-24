"""Verify complete GCC alternate-format coverage and independent replacements."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_debug_formats import (
    BTF,
    CODEVIEW,
    GCC_VERSION,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_debug_formats import replay
from abiforge.run.single_factors import run


def test_debug_format_schedule_preserves_order_and_frontend_notes():
    joint = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    assert len(joint) == len(artifacts) == 946
    assert len(set(joint.values())) == 18
    assert len(set(artifacts.values())) == 14
    assert Profile("c", ("-gctf0", BTF)).conflict == "btf"
    assert Profile("c", (BTF, "-gctf0")).conflict == "ctf"
    assert Profile("c", ("-gctf", "-g0")).dwarf_mode == "line-only"
    assert Profile("c", ("-g0", "-gctf")).dwarf_mode == "full"
    assert Profile("c", ("-g0", "-gctf", "-gctf0")).alternate_format is None
    assert Profile("c", ("-g0", "-gctf", "-gctf0")).dwarf_mode == "full"
    cpp_ctf = Profile("c++", ("-gctf",))
    cpp_default = Profile("c++", ())
    assert joint[cpp_ctf] != joint[cpp_default]
    assert artifacts[cpp_ctf] == artifacts[cpp_default]


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_debug_format_schedules_match_complete_reference(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("nm", "readelf")
    ):
        pytest.skip("requires native Linux x86-64 GCC and GNU binutils")
    for candidate in ("g++", "g++-14"):
        cc = which(candidate)
        if cc and run([cc, "-dumpfullversion"], None).stdout.strip() == GCC_VERSION:
            break
    else:
        pytest.skip(f"requires GCC {GCC_VERSION}")
    full = replay(tmp_path / "reference", cc)
    compact = replay(tmp_path / "compact schedule", cc, compact=True)
    artifacts = replay(tmp_path / "artifact schedule", cc, artifacts_only=True)
    assert [len(r["rows"]) for r in (full, compact, artifacts)] == [946, 18, 14]
    assert full["controls"] == compact["controls"] == artifacts["controls"]
    assert full["certificate"] == compact["certificate"] == artifacts["certificate"]
    assert full["controls"]["original_client"] == 19
    assert full["controls"]["invalid_levels"]["-gctf4"]["exit"] == 1
    assert full["controls"]["invalid_levels"]["-gbtf0"]["exit"] == 1

    cert = full["certificate"]
    counts: Counter[tuple[int, str]] = Counter()
    notes = 0
    for name, row in full["rows"].items():
        joint_rep = cert["profile_to_representative"][name]
        artifact_rep = cert["artifact_profile_to_representative"][name]
        joint = row["observation"]
        artifact = row["artifact_observation"]
        assert joint == compact["rows"][joint_rep]["observation"], name
        assert artifact == artifacts["rows"][artifact_rep]["artifact_observation"], name
        assert joint["diagnostics"]["original"] == joint["diagnostics"]["swapped"], name
        notes += bool(joint["diagnostics"]["original"])
        status = artifact["original"]["exit"]
        assert status == artifact["swapped"]["exit"], name
        if status:
            assert joint["frontend"] is None, name
            assert (
                artifact["original"]["object"] is artifact["swapped"]["object"] is None
            ), name
            assert artifact["checker"] is artifact["client"] is None, name
            error = artifact["original"]["driver_error"]
            assert error == artifact["swapped"]["driver_error"], name
            counts[status, error.split("'")[1]] += 1
        else:
            assert artifact["client"] == {"original": 19, "swapped": 25}, name
            counts[status, artifact["checker"]["verdict"]] += 1
    assert notes == 268
    assert counts == {
        (0, "BREAKING"): 559,
        (0, "NO_CHANGE"): 187,
        (1, "ctf"): 100,
        (1, "btf"): 100,
    }

    def observation(*flags: str):
        return full["rows"][Profile("c", flags).name]["artifact_observation"]

    assert observation(CODEVIEW) == observation()
    assert observation("-gdwarf-5", CODEVIEW) == observation("-gdwarf-5")
    ctf = observation("-gctf")
    btf = observation(BTF)
    assert ctf["original"]["linked"]["ctf_magic"] == "0xdff2"
    assert ctf["original"]["linked"]["ctf_offsets_bits"] == {"left": 0, "right": 32}
    assert ctf["swapped"]["linked"]["ctf_offsets_bits"] == {"left": 32, "right": 0}
    assert btf["original"]["linked"]["btf_offsets_bits"] == {"left": 0, "right": 32}
    assert btf["swapped"]["linked"]["btf_offsets_bits"] == {"left": 32, "right": 0}
    thin = observation("-gctf", "-g0")["original"]["linked"]
    assert ".debug_line" in thin["debug_sections"]
    assert thin["ctf_magic"] == "0xdff2"
    assert thin["ctf_offsets_bits"] == thin["dwarf_offsets_bits"] == {}

    cli = full["controls"]["public_comparisons"]
    assert cli["ctf_only_layout_change"] == {
        "verdict": "UNCONFIRMED",
        "exit": 1,
        "changes": [],
    }
    # The layout did change: line tables are no evidence that it did not.
    assert cli["ctf_with_line_only_dwarf"] == {
        "verdict": "UNCONFIRMED",
        "exit": 1,
        "changes": [],
    }
    for control, kind in (
        ("btf_only_layout_change", "struct_field_offset_changed"),
        ("ctf_with_dwarf_layout_change", "type_field_offset_changed"),
        ("btf_with_dwarf_layout_change", "type_field_offset_changed"),
    ):
        result = cli[control]
        assert (result["verdict"], result["exit"]) == ("BREAKING", 4)
        assert result["changes"].count(kind) == 2
