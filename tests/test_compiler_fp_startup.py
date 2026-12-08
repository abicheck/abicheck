from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.model.compiler_fp_startup import (
    DAZ,
    FAST,
    NO_DAZ,
    NO_START,
    OFAST,
    PRECISIONS,
    PROFILES,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_fp_startup import replay
from abiforge.run.single_factors import run


def test_floating_startup_projects_ordered_objects_and_runtime_precedence() -> None:
    assert len(PROFILES) == len(set(PROFILES)) == 860
    joint = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    runtime = minimum_cover(runtime_only=True)
    assert [len(set(cover.values())) for cover in (joint, artifacts, runtime)] == [
        576,
        258,
        6,
    ]
    narrow, medium, wide = PRECISIONS
    ordered = Profile(executable=(wide, narrow))
    assert ordered.executable_objects == ("crtprec32.o", "crtprec80.o")
    assert joint[ordered] == joint[Profile(executable=(narrow, wide))]
    assert artifacts[ordered] != artifacts[Profile(executable=(wide,))]
    assert runtime[ordered] == runtime[Profile()]
    assert Profile((narrow, DAZ), (medium, NO_DAZ)).expected_state == (2, True)
    omitted = Profile((NO_START, narrow, DAZ))
    assert omitted.provider_objects == ()
    assert artifacts[omitted] != artifacts[Profile()]
    assert runtime[omitted] == runtime[Profile()]
    assert Profile((FAST,)).provider_objects == ()
    assert Profile(executable=(FAST,)).executable_objects == ("crtfastmath.o",)
    assert Profile(executable=(OFAST, NO_DAZ)).expected_state == (3, False)


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_floating_startup_schedules_match_complete_reference(tmp_path: Path) -> None:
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
    runtime = replay(tmp_path / "runtime schedule", cc, runtime_only=True)
    schedules = (
        (compact, "profile_to_representative", "observation"),
        (
            artifacts,
            "artifact_profile_to_representative",
            "artifact_observation",
        ),
        (runtime, "runtime_profile_to_representative", "runtime_observation"),
    )
    assert [
        len(report["rows"]) for report in (reference, compact, artifacts, runtime)
    ] == [
        860,
        576,
        258,
        6,
    ]
    for schedule, mapping, projection in schedules:
        assert reference["controls"] == schedule["controls"]
        assert reference["certificate"] == schedule["certificate"]
        representatives = reference["certificate"][mapping]
        for name, row in reference["rows"].items():
            assert (
                row[projection] == schedule["rows"][representatives[name]][projection]
            ), name

    states: Counter[tuple[int, bool]] = Counter()
    for row in reference["rows"].values():
        evidence = row["runtime_observation"]
        before = evidence["client"]["original"]
        after = evidence["client"]["swapped"]
        assert (before["score"], after["score"]) == (24, 34)
        assert before["daz"] == before["ftz"] == after["daz"] == after["ftz"]
        assert evidence["checker"]["verdict"] == "BREAKING"
        assert [entry[0] for entry in evidence["checker"]["findings"]].count(
            "TYPE_FIELD_OFFSET_CHANGED"
        ) == 2
        states[before["x87_precision_field"], before["daz"]] += 1
    assert states == {
        (0, False): 29,
        (0, True): 41,
        (2, False): 93,
        (2, True): 89,
        (3, False): 315,
        (3, True): 293,
    }

    rows = reference["rows"]
    narrow, medium, wide = PRECISIONS
    ordered = rows[Profile(executable=(wide, narrow)).name]["observation"]
    assert ordered["driver"]["executable"]["ordered_startup_objects"] == (
        "crtprec32.o",
        "crtprec80.o",
    )
    colocated = rows[Profile((narrow, DAZ), (medium, NO_DAZ)).name]["observation"]
    state = colocated["client"]["original"]
    assert state["x87_precision_field"] == 2
    assert (state["cancellation_at_2_to_24"], state["cancellation_at_2_to_54"]) == (
        "0x1p+0",
        "0x0p+0",
    )
    assert state["daz"] and state["subnormal_sum_bits"] == 0
    omitted = rows[Profile((NO_START, narrow, DAZ)).name]["observation"]
    assert omitted["provider"]["original"]["init_array_entries"] == 0
    assert omitted["client"]["original"]["x87_precision_field"] == 3
    assert omitted["client"]["original"]["subnormal_sum_bits"] == 2
    public = reference["controls"]["public_comparisons"]
    assert public["same_layout_with_fp_initializer"]["verdict"] == "NO_CHANGE"
    assert public["reordered_layout_with_fp_initializer"]["verdict"] == "BREAKING"
