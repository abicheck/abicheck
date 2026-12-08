from __future__ import annotations

import json
import platform
from pathlib import Path
from shutil import which
from typing import Any

import pytest

from abiforge.model.compiler_array_warnings import PROFILES, Profile
from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.run.compiler_array_warnings import replay
from abiforge.run.single_factors import run


def test_array_warning_domain_covers_thresholds_and_ordered_size_options() -> None:
    assert len(PROFILES) == len(set(PROFILES)) == 2668
    profiles = set(PROFILES)
    for language in ("c", "c++"):
        for optimization in ("-O0", "-O2"):
            assert Profile(language, optimization, ("-Warray-bounds=2",)) in profiles
            low, high = "-Wvla-larger-than=119", "-Wvla-larger-than=120"
            assert Profile(language, optimization, (low, high)) in profiles
            assert Profile(language, optimization, (high, low)) in profiles
            metric, binary = "-Walloca-larger-than=1kB", "-Walloca-larger-than=1KB"
            assert Profile(language, optimization, (metric, binary)) in profiles
            assert Profile(language, optimization, (binary, metric)) in profiles
            assert (
                Profile(language, optimization, ("-Werror=alloca-larger-than=127",))
                in profiles
            )


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_array_warning_schedules_match_complete_reference(tmp_path: Path) -> None:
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
    assert len(full["rows"]) == 2668
    assert len(diagnostic["rows"]) == cert["minimum_replacements"] == 254
    assert len(artifact["rows"]) == cert["minimum_artifact_replacements"] == 5
    assert (
        sum(row["observation"]["compile_exit"] for row in full["rows"].values()) == 973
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

    def observed(
        *options: str, language: str = "c", optimization: str = "-O2"
    ) -> dict[str, Any]:
        result: dict[str, Any] = full["rows"][
            Profile(language, optimization, options).name
        ]["observation"]
        return result

    union = observed("-Warray-bounds=2")
    for level in range(3):
        result = observed(f"-Warray-bounds={level}")
        messages = [
            item["message"]
            for item in result["probe"]["diagnostics"]
            if item.get("option") == "-Warray-bounds="
        ]
        assert len(messages) == level
        assert any("intermediate array offset" in message for message in messages) == (
            level == 2
        )
        assert result["providers"] == union["providers"]
    for level in range(3):
        result = observed(f"-Warray-parameter={level}")
        assert (
            sum(
                item.get("option") == "-Warray-parameter="
                for item in result["probe"]["diagnostics"]
            )
            == level
        )

    for size, level in (("119", 2), ("120", 1), ("1kB", 1), ("1KB", 0), ("1KiB", 0)):
        diagnostics = observed(f"-Wvla-larger-than={size}")["probe"]["diagnostics"]
        assert (
            sum(item.get("option") == "-Wvla-larger-than=" for item in diagnostics)
            == level
        )
    assert all(
        item.get("option") != "-Wvla-larger-than="
        for item in observed("-Wvla-larger-than=119", optimization="-O0")["probe"][
            "diagnostics"
        ]
    )
    enabled = observed("-Wall", "-Wzero-length-bounds")
    disabled = observed("-Wall", "-Wno-zero-length-bounds")
    assert any(
        item.get("option") == "-Wzero-length-bounds"
        for item in enabled["probe"]["diagnostics"]
    )
    assert all(
        item.get("option") != "-Wzero-length-bounds"
        for item in disabled["probe"]["diagnostics"]
    )

    refused = observed("-Werror=alloca-larger-than=127")
    assert refused["compile_exit"] == 1
    assert (
        refused["probe_object_sha256"]
        is refused["providers"]
        is refused["client"]
        is None
    )
    assert any(
        item.get("option") == "-Werror=alloca-larger-than="
        for item in refused["probe"]["diagnostics"]
    )
    for language, frontend in (("c", "C"), ("c++", "C++")):
        notices = observed("-Warray-temporaries", language=language)["probe"][
            "driver_diagnostics"
        ]
        assert len(notices) == 1
        assert f"valid for Fortran but not for {frontend}" in notices[0]

    assert union["client"] == {
        "original": [24, -1, 4, 13, -1],
        "swapped": [34, -1, 4, 13, -1],
    }
    assert union["checker"]["verdict"] == "BREAKING"
    assert [entry[0] for entry in union["checker"]["findings"]].count(
        "TYPE_FIELD_OFFSET_CHANGED"
    ) == 2
    controls = full["controls"]
    assert controls["public_comparisons"]["same_layout"]["verdict"] == "NO_CHANGE"
    assert controls["public_comparisons"]["reordered_layout"]["verdict"] == "BREAKING"
    assert all(result["exit"] == 1 for result in controls["invalid_options"].values())
    for option in ("-Walloca-larger-than", "-Wvla-larger-than"):
        assert [
            controls["threshold_units_in_bytes"][f"{option}={unit}"]
            for unit in ("1kB", "1KB", "1KiB")
        ] == [1000, 1024, 1024]
        negated = "-Wno-" + option[2:]
        for language in ("c", "c++"):
            for optimization in ("-O0", "-O2"):
                threshold = observed(
                    f"{option}=127", language=language, optimization=optimization
                )
                assert threshold == observed(
                    f"{negated}=127", language=language, optimization=optimization
                )
                assert threshold == observed(
                    f"{option}=119",
                    f"{negated}=127",
                    language=language,
                    optimization=optimization,
                )
            disabled = observed(f"{option}=119", negated, language=language)
            assert all(
                item.get("option") != option + "="
                for item in disabled["probe"]["diagnostics"]
            )
