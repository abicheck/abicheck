from __future__ import annotations

import platform
from pathlib import Path
from shutil import which
from typing import Any

import pytest

from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.model.compiler_numeric_warnings import PROFILES, Profile, minimum_cover
from abiforge.run.compiler_numeric_warnings import replay
from abiforge.run.single_factors import run


def test_numeric_warning_model_keeps_specific_diagnostics_and_binary_modes() -> None:
    assert len(PROFILES) == len(set(PROFILES)) == 2488
    assert len(set(minimum_cover().values())) == 92
    assert len(set(minimum_cover(artifacts_only=True).values())) == 13
    parent = Profile(warnings=("-Werror=conversion",))
    suppressed = Profile(warnings=("-Werror=conversion", "-Wno-error=float-conversion"))
    earlier = Profile(warnings=("-Wno-error=float-conversion", "-Werror=conversion"))
    assert ("error", "float-conversion", "narrow") in parent.diagnostics
    assert ("warning", "float-conversion", "narrow") in suppressed.diagnostics
    assert earlier.diagnostics == parent.diagnostics
    assert minimum_cover()[suppressed] != minimum_cover()[parent]
    cpp = Profile("c++", warnings=parent.warnings)
    assert all(warning != "sign-conversion" for _, warning, _ in cpp.diagnostics)
    strict = Profile(optimization="-O0", warnings=("-Wstrict-overflow=5",))
    assert ("warning", "strict-overflow", "strict_five") in strict.diagnostics
    wrapping = Profile(warnings=strict.warnings, overflow=("-fwrapv",))
    trapping = Profile(warnings=strict.warnings, overflow=("-ftrapv",))
    assert wrapping.diagnostics == trapping.diagnostics == Profile().diagnostics
    assert wrapping.artifact_key != trapping.artifact_key


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_numeric_warning_schedules_match_complete_reference(tmp_path: Path) -> None:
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

    full = replay(tmp_path / "reference grid", cc)
    compact = replay(tmp_path / "diagnostic schedule", cc, compact=True)
    artifact = replay(tmp_path / "artifact schedule", cc, artifacts_only=True)
    assert [len(report["rows"]) for report in (full, compact, artifact)] == [
        2488,
        92,
        13,
    ]
    for report, mapping, projection in (
        (compact, "profile_to_representative", "observation"),
        (artifact, "artifact_profile_to_representative", "artifact_observation"),
    ):
        assert report["controls"] == full["controls"]
        assert report["certificate"] == full["certificate"]
        representatives = full["certificate"][mapping]
        for name, row in full["rows"].items():
            assert (
                row[projection] == report["rows"][representatives[name]][projection]
            ), name

    def observed(profile: Profile) -> dict[str, Any]:
        row: dict[str, Any] = full["rows"][profile.name]["observation"]
        return row

    rejected = observed(Profile(warnings=("-Werror=conversion",)))
    assert rejected["compile_exit"] == 1
    assert rejected["providers"] is rejected["client"] is rejected["checker"] is None
    assert ("error", "sign-conversion", "change_sign") in rejected["diagnostics"]
    warnings = ("-Wstrict-overflow=5",)
    strict = observed(Profile("c++", "-O0", warnings))
    assert (
        strict["diagnostics"].count(("warning", "strict-overflow", "strict_five")) == 3
    )
    assert strict["client"]["original"]["signed_boundary"] is None
    wrap = observed(Profile(warnings=warnings, overflow=("-fwrapv",)))
    trap = observed(Profile(warnings=warnings, overflow=("-ftrapv",)))
    assert wrap["diagnostics"] == trap["diagnostics"]
    assert wrap["client"]["original"]["signed_boundary"] == {"exit": 0, "output": "0"}
    assert trap["client"]["original"]["signed_boundary"] == {"exit": 65, "output": ""}
    assert all(
        import_.split("@")[0] in ("__addvsi3", "__mulvsi3")
        for import_ in trap["providers"]["original"]["trap_imports"]
    )
    all_outcomes = [row["observation"] for row in full["rows"].values()]
    assert sum(row["compile_exit"] for row in all_outcomes) == 660
    assert (
        sum(
            row["client"] is not None
            and row["client"]["original"]["signed_boundary"] is not None
            for row in all_outcomes
        )
        == 396
    )
    assert trap["client"]["swapped"]["values"][0] == "34"
    assert trap["checker"]["verdict"] == "BREAKING"
    assert [entry[0] for entry in trap["checker"]["findings"]].count(
        "TYPE_FIELD_OFFSET_CHANGED"
    ) == 2
    controls = full["controls"]
    assert controls["out_of_range"]["exit"] == 1
    assert (
        controls["public_comparisons"]["quiet_equal_layout"]["verdict"] == "NO_CHANGE"
    )
    assert (
        controls["public_comparisons"]["quiet_reordered_layout"]["verdict"]
        == "BREAKING"
    )
