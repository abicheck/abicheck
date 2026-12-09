from __future__ import annotations

import platform
from pathlib import Path
from shutil import which
from typing import Any

import pytest

from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.model.compiler_fp_contraction import (
    CONTRACT,
    FMA,
    FUSED_RESULT,
    NO_AVX,
    PROFILES,
    UNFUSED_RESULT,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_fp_contraction import replay
from abiforge.run.single_factors import run

ON = CONTRACT + "on"
FAST = CONTRACT + "fast"


def test_contraction_model_distinguishes_reported_policy_from_instructions() -> None:
    assert len(PROFILES) == len(set(PROFILES)) == 896
    sizes = [
        len(set(cover.values()))
        for cover in (
            minimum_cover(),
            minimum_cover(artifacts_only=True),
            minimum_cover(runtime_only=True),
        )
    ]
    assert sizes == [110, 21, 3]

    strict = Profile(isa=(FMA,))
    gnu = Profile("-std=gnu11", isa=(FMA,))
    assert strict.reported_contraction == gnu.reported_contraction == "fast"
    assert strict.fused_instructions == (False, False, False, True)
    assert gnu.fused_instructions == (True, True, False, True)

    low = Profile(optimization="-O0", isa=(FMA,), contraction=(ON,))
    assert low.fused_instructions == (True, False, False, True)
    assert Profile(isa=(FMA, NO_AVX)).vector_features == (False, False)
    assert Profile(isa=(NO_AVX, FMA)).vector_features == (True, True)


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_contraction_schedules_match_complete_reference(tmp_path: Path) -> None:
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("as", "ld.bfd", "nm", "objdump")
    ):
        pytest.skip("requires Linux x86-64 and GNU binutils")
    cpuinfo = Path("/proc/cpuinfo").read_text()
    if not {"avx", "fma"} <= set(cpuinfo.split()):
        pytest.skip("requires native AVX and FMA3")
    for candidate in ("g++", "g++-14"):
        cc = which(candidate)
        if cc and run([cc, "-dumpfullversion"], None).stdout.strip() == GCC_VERSION:
            break
    else:
        pytest.skip(f"requires GCC {GCC_VERSION}")

    full = replay(tmp_path / "reference grid", cc)
    compact = replay(tmp_path / "compiler schedule", cc, compact=True)
    artifact = replay(tmp_path / "artifact schedule", cc, artifacts_only=True)
    runtime = replay(tmp_path / "runtime schedule", cc, runtime_only=True)
    assert [len(report["rows"]) for report in (full, compact, artifact, runtime)] == [
        896,
        110,
        21,
        3,
    ]
    for report, mapping, projection in (
        (compact, "profile_to_representative", "observation"),
        (artifact, "artifact_profile_to_representative", "artifact_observation"),
        (runtime, "runtime_profile_to_representative", "runtime_observation"),
    ):
        assert report["controls"] == full["controls"]
        assert report["certificate"] == full["certificate"]
        representatives = full["certificate"][mapping]
        for name, row in full["rows"].items():
            assert (
                row[projection] == report["rows"][representatives[name]][projection]
            ), name

    def measured(profile: Profile) -> dict[str, Any]:
        observation: dict[str, Any] = full["rows"][profile.name]["observation"]
        return observation

    strict = measured(Profile(isa=(FMA,)))
    gnu = measured(Profile("-std=gnu11", isa=(FMA,)))
    assert strict["settings"]["reported_contraction"] == "fast"
    assert gnu["settings"]["reported_contraction"] == "fast"
    assert strict["client"]["original"]["arithmetic"]["in_expression"] == UNFUSED_RESULT
    assert gnu["client"]["original"]["arithmetic"]["in_two_statements"] == FUSED_RESULT
    low = measured(Profile(optimization="-O0", isa=(FMA,), contraction=(ON,)))
    assert tuple(low["client"]["original"]["arithmetic"].values()) == (
        FUSED_RESULT,
        UNFUSED_RESULT,
        UNFUSED_RESULT,
        FUSED_RESULT,
    )
    software = measured(Profile(isa=(FMA, NO_AVX), contraction=(FAST,)))
    hardware = measured(Profile(isa=(NO_AVX, FMA), contraction=(FAST,)))
    assert software["original"]["needed"] == ["libm.so.6"]
    assert software["original"]["fma_import"] == ["fma@GLIBC_2.2.5"]
    assert software["client"]["original"]["arithmetic"]["explicit_fma"] == FUSED_RESULT
    assert hardware["original"]["needed"] == hardware["original"]["fma_import"] == []
    assert hardware["client"]["swapped"]["score"] == 34
    assert hardware["checker"]["verdict"] == "BREAKING"
    assert [entry[0] for entry in hardware["checker"]["findings"]].count(
        "TYPE_FIELD_OFFSET_CHANGED"
    ) == 2
    controls = full["controls"]
    assert controls["invalid_contraction"]["exit"] == 1
    assert (
        controls["public_comparisons"]["same_layout_with_fma"]["verdict"]
        == "COMPATIBLE"
    )
    assert (
        controls["public_comparisons"]["reordered_layout_with_fma"]["verdict"]
        == "BREAKING"
    )
