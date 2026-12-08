from __future__ import annotations

import json
import platform
from pathlib import Path
from shutil import which
from typing import Any

import pytest

from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.model.compiler_switch_warnings import PROFILES, Profile
from abiforge.run.compiler_observation_schedules import measure_schedule
from abiforge.run.compiler_switch_warnings import replay
from abiforge.run.single_factors import run


def test_switch_warning_domain_covers_ordered_fallthrough_and_enum_options() -> None:
    assert len(PROFILES) == len(set(PROFILES)) == 1720
    profiles = set(PROFILES)
    for language in ("c", "c++"):
        for optimization in ("-O0", "-O2"):
            for level in range(6):
                assert (
                    Profile(
                        language, optimization, (f"-Wimplicit-fallthrough={level}",)
                    )
                    in profiles
                )
            level_five = "-Wimplicit-fallthrough=5"
            promote = "-Werror=implicit-fallthrough"
            assert Profile(language, optimization, (level_five, promote)) in profiles
            assert Profile(language, optimization, (promote, level_five)) in profiles
        assert Profile(language, "-O2", ("-Wswitch-enum", "-Wno-switch")) in profiles
        assert Profile(language, "-O2", ("-Wno-switch", "-Wswitch-enum")) in profiles


def test_observation_schedules_require_complete_consistent_reference() -> None:
    profiles = (
        Profile("c", "-O2", ()),
        Profile("c", "-O2", ("-Wall",)),
        Profile("c", "-O2", ("-Wno-error",)),
    )

    def observe(profile: Profile) -> dict[str, Any]:
        artifact = {"compile_exit": 0}
        return {
            "flags": list(profile.flags),
            "observation": {
                **artifact,
                "diagnostics": list(profile.options) == ["-Wall"],
            },
            "artifact_observation": artifact,
        }

    full = measure_schedule(
        profiles,
        observe,
        compiler="gcc",
        target="native",
        controls={},
        reference=None,
        artifacts_only=False,
    )
    assert full["certificate"]["minimum_replacements"] == 2
    assert full["certificate"]["minimum_artifact_replacements"] == 1
    sample = measure_schedule(
        profiles,
        observe,
        compiler="gcc",
        target="native",
        controls={},
        reference=None,
        artifacts_only=False,
        sample=(profiles[1],),
    )
    assert sample["mode"] == "sample"
    assert sample["rows"] == {profiles[1].name: full["rows"][profiles[1].name]}
    assert "certificate" not in sample
    incomplete = {**full, "rows": {profiles[0].name: full["rows"][profiles[0].name]}}
    with pytest.raises(ValueError, match="complete declared profile domain"):
        measure_schedule(
            profiles,
            observe,
            compiler="gcc",
            target="native",
            controls={},
            reference=incomplete,
            artifacts_only=False,
        )


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_switch_warning_schedules_match_complete_reference(tmp_path: Path) -> None:
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("as", "ld.bfd", "nm")
    ):
        pytest.skip("requires Linux x86-64 and GNU binutils")
    for candidate in ("g++", "g++-14"):
        cc = which(candidate)
        if cc and run([cc, "-dumpfullversion"], None).stdout.strip() == GCC_VERSION:
            break
    else:
        pytest.skip(f"requires GCC {GCC_VERSION}")

    full = json.loads(json.dumps(replay(tmp_path / "reference grid", cc)))
    diagnostic = replay(tmp_path / "diagnostic schedule", cc, reference=full)
    artifact = replay(
        tmp_path / "artifact schedule", cc, reference=full, artifacts_only=True
    )
    cert = full["certificate"]
    assert len(full["rows"]) == 1720
    assert len(diagnostic["rows"]) == cert["minimum_replacements"] == 212
    assert len(artifact["rows"]) == cert["minimum_artifact_replacements"] == 5
    assert (
        sum(row["observation"]["compile_exit"] for row in full["rows"].values()) == 563
    )
    for report, mapping, projection in (
        (diagnostic, "profile_to_representative", "observation"),
        (artifact, "artifact_profile_to_representative", "artifact_observation"),
    ):
        assert report["controls"] == full["controls"]
        assert report["certificate"] == cert
        representatives = cert[mapping]
        assert set(representatives) == set(full["rows"])
        rebuilt = json.loads(json.dumps(report["rows"]))
        for name, row in full["rows"].items():
            assert row[projection] == rebuilt[representatives[name]][projection], name
        assert len(rebuilt) == len(
            {
                json.dumps(row[projection], sort_keys=True)
                for row in full["rows"].values()
            }
        )

    def observed(*options: str, language: str = "c") -> dict[str, Any]:
        result: dict[str, Any] = full["rows"][Profile(language, "-O2", options).name][
            "observation"
        ]
        return result

    for language in ("c", "c++"):
        for level in range(6):
            actual = observed(f"-Wimplicit-fallthrough={level}", language=language)
            assert (
                sum(
                    row.get("option") == "-Wimplicit-fallthrough="
                    for row in actual["diagnostics"]
                )
                == level
            )
            for optimization in ("-O0", "-O2"):
                inline = Profile(
                    language, optimization, (f"-Werror=implicit-fallthrough={level}",)
                )
                ordered = Profile(
                    language,
                    optimization,
                    ("-Werror=implicit-fallthrough", f"-Wimplicit-fallthrough={level}"),
                )
                assert (
                    full["rows"][inline.name]["observation"]
                    == full["rows"][ordered.name]["observation"]
                )
        earlier = observed(
            "-Wimplicit-fallthrough=5",
            "-Werror=implicit-fallthrough",
            language=language,
        )
        later = observed(
            "-Werror=implicit-fallthrough",
            "-Wimplicit-fallthrough=5",
            language=language,
        )
        for row, level in ((earlier, 3), (later, 5)):
            assert row["compile_exit"] == 1
            assert row["providers"] is row["client"] is row["checker"] is None
            assert (
                sum(
                    item.get("option") == "-Werror=implicit-fallthrough="
                    for item in row["diagnostics"]
                )
                == level
            )

    group = observed("-Wswitch")
    enum_cases = observed("-Wswitch-enum")
    defaults = observed("-Wswitch-default")
    for row, warning, count in (
        (group, "-Wswitch", 1),
        (enum_cases, "-Wswitch-enum", 3),
        (defaults, "-Wswitch-default", 2),
    ):
        assert (
            sum(item.get("option") == warning for item in row["diagnostics"]) == count
        )

    cpp = observed("-Wjump-misses-init", language="c++")
    c = observed("-Wjump-misses-init")
    assert cpp["driver_diagnostics"] == [
        "cc1plus: warning: command-line option '-Wjump-misses-init' is valid for C/ObjC but not for C++"
    ]
    assert c["driver_diagnostics"] == []
    assert (
        sum(item.get("option") == "-Wjump-misses-init" for item in c["diagnostics"])
        == 2
    )
    assert (
        observed("-Wjump-misses-init", "-Werror", language="c++")["compile_exit"] == 1
    )
    assert group["providers"] == enum_cases["providers"] == defaults["providers"]
    scores = [0, 0, 3, 1, 2, 0, 5, 5, 5, 5, 5, 5, 5, 3, 3, 3, -1]
    assert group["client"] == {"original": [24, *scores], "swapped": [34, *scores]}
    assert group["checker"]["verdict"] == "BREAKING"
    assert [entry[0] for entry in group["checker"]["findings"]].count(
        "TYPE_FIELD_OFFSET_CHANGED"
    ) == 2
    controls = full["controls"]
    assert controls["public_comparisons"]["same_layout"]["verdict"] == "NO_CHANGE"
    assert controls["public_comparisons"]["reordered_layout"]["verdict"] == "BREAKING"
    assert controls["out_of_range"]["exit"] == 1
