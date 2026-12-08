"""Prove GCC floating evaluation schedules through independent native replay."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.model.compiler_fp_evaluation import (
    HARD,
    MATH,
    NO_RETURN_X87,
    NO_X87,
    PRECISION,
    PROFILES,
    SOFT,
    STORE,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_fp_evaluation import replay
from abiforge.run.single_factors import run


def test_floating_evaluation_projects_verified_rounding_and_hardware_effects():
    assert len(PROFILES) == len(set(PROFILES)) == 1140
    joint = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    assert len(set(joint.values())) == 96
    assert len(set(artifacts.values())) == 20
    x87 = Profile((MATH + "387",))
    assert x87.client_results == (1, 0)
    fast = Profile((MATH + "387", PRECISION + "fast"))
    assert fast.client_results == (1, 1)
    stored = Profile((MATH + "387", PRECISION + "fast", STORE))
    assert stored.client_results == (0, 0)
    assert artifacts[stored] != artifacts[fast]
    assert artifacts[Profile((MATH + "both",))] == artifacts[Profile()]
    assert joint[Profile((MATH + "both",))] != joint[Profile()]
    assert Profile((MATH + "387", SOFT, HARD)).hardware
    soft = Profile((MATH + "387", HARD, SOFT))
    assert not soft.hardware and soft.software_helpers
    assert Profile((MATH + "387", NO_RETURN_X87)).extended_refused
    assert Profile((MATH + "387", PRECISION + "16")).precision_refused
    assert not Profile((MATH + "387", PRECISION + "16", NO_X87)).precision_refused


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_floating_evaluation_schedules_match_complete_reference(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("as", "ld.bfd", "nm", "objdump", "readelf")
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
    assert [len(report["rows"]) for report in (reference, compact, artifacts)] == [
        1140,
        96,
        20,
    ]
    assert reference["controls"] == compact["controls"] == artifacts["controls"]
    assert (
        reference["certificate"] == compact["certificate"] == artifacts["certificate"]
    )
    cert = reference["certificate"]
    stages: Counter[tuple[int, int | None, int]] = Counter()
    values: Counter[tuple[float, float]] = Counter()
    warnings = 0
    for profile in PROFILES:
        row = reference["rows"][profile.name]
        rep = cert["profile_to_representative"][profile.name]
        artifact_rep = cert["artifact_profile_to_representative"][profile.name]
        assert row["observation"] == compact["rows"][rep]["observation"], profile.name
        assert (
            row["artifact_observation"]
            == artifacts["rows"][artifact_rep]["artifact_observation"]
        ), profile.name
        actual = row["artifact_observation"]
        old, new, wide = actual["original"], actual["swapped"], actual["extended"]
        assert old["compile"] == new["compile"]
        assert old["link"] == new["link"]
        warnings += any("warning:" in line for line in old["compile"]["diagnostics"])
        compiled = old["compile"]["exit"]
        linked = None if old["link"] is None else old["link"]["exit"]
        stages[compiled, linked, wide["compile"]["exit"]] += 1
        if compiled or linked:
            assert (
                old["library"]
                is new["library"]
                is actual["narrow_client"]
                is actual["checker"]
                is None
            )
        else:
            assert actual["checker"]["verdict"] == "BREAKING"
            assert [entry[0] for entry in actual["checker"]["findings"]].count(
                "TYPE_FIELD_OFFSET_CHANGED"
            ) == 2
            before, after = (
                actual["narrow_client"]["original"],
                actual["narrow_client"]["swapped"],
            )
            assert (before["score"], after["score"]) == (24, 34)
            assert (before["expression"], before["assignment"]) == (
                after["expression"],
                after["assignment"],
            )
            values[
                float.fromhex(before["expression"]), float.fromhex(before["assignment"])
            ] += 1
        if wide["compile"]["exit"]:
            assert wide["object"] is wide["library"] is wide["client_value"] is None
        else:
            assert wide["library"]["long_double_size"] == 16
            assert float.fromhex(wide["client_value"]) == 5.75

    assert warnings == 214
    assert stages == {(0, 0, 0): 527, (0, 0, 1): 494, (0, 1, 1): 94, (1, None, 1): 25}
    assert values == {(0.0, 0.0): 936, (1.0, 0.0): 62, (1.0, 1.0): 23}

    def measured(*flags: str):
        return reference["rows"][Profile(flags).name]["observation"]

    x87 = measured(MATH + "387")
    assert x87["compiler_settings"]["macros"]["__FLT_EVAL_METHOD__"] == "2"
    assert (
        x87["original"]["object"]["instructions"]["expression"]["x87_add_sub_count"]
        == 2
    )
    assert x87["narrow_client"]["original"]["assignment"] == "0x0p+0"
    fast = measured(MATH + "387", PRECISION + "fast")
    assert fast["narrow_client"]["original"]["assignment"] == "0x1p+0"
    store = measured(MATH + "387", PRECISION + "fast", STORE)
    assert store["narrow_client"]["original"]["expression"] == "0x0p+0"
    soft = measured(MATH + "387", NO_X87)
    assert set(soft["original"]["link"]["undefined_helpers"]) == {
        "__adddf3",
        "__subdf3",
    }
    assert soft["extended"]["compile"]["exit"] == 1

    public = reference["controls"]["public_comparisons"]
    assert public["same_layout_with_x87_evaluation"] == {
        "exit": 0,
        "verdict": "NO_CHANGE",
        "changes": [],
    }
    breaking = public["reordered_layout_with_x87_evaluation"]
    assert (breaking["verdict"], breaking["exit"]) == ("BREAKING", 4)
    assert breaking["changes"].count("type_field_offset_changed") == 2
