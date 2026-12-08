from __future__ import annotations

import json
import platform
from collections import Counter
from pathlib import Path
from shutil import which
from typing import Any

import pytest

from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.model.compiler_format_warnings import PROFILES, Profile
from abiforge.run.compiler_format_warnings import replay
from abiforge.run.single_factors import run


def test_format_warning_domain_preserves_ordered_parent_and_member_flags() -> None:
    assert len(PROFILES) == len(set(PROFILES)) == 2144
    profiles = set(PROFILES)
    for language in ("c", "c++"):
        for optimization in ("-O0", "-O2"):
            assert Profile(language, optimization, ("-Wformat-overflow=2",)) in profiles
            assert (
                Profile(language, optimization, ("-Wformat-truncation=2",)) in profiles
            )
        group = "-Wformat=0"
        member = "-Werror=format-security"
        assert Profile(language, "-O2", (group, member)) in profiles
        assert Profile(language, "-O2", (member, group)) in profiles
        assert (
            Profile(language, "-O2", ("-Wformat=2", "-Wno-format-security")) in profiles
        )


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_format_warning_schedules_match_complete_reference(tmp_path: Path) -> None:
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

    # The same JSON round trip is used by the standalone CLI.
    full = json.loads(json.dumps(replay(tmp_path / "reference grid", cc)))
    diagnostic = replay(tmp_path / "diagnostic schedule", cc, reference=full)
    artifact = replay(
        tmp_path / "artifact schedule", cc, reference=full, artifacts_only=True
    )
    cert = full["certificate"]
    assert len(full["rows"]) == 2144
    assert len(diagnostic["rows"]) == cert["minimum_replacements"] == 204
    assert len(artifact["rows"]) == cert["minimum_artifact_replacements"] == 5
    assert (
        sum(row["observation"]["compile_exit"] for row in full["rows"].values()) == 602
    )

    for report, mapping, projection in (
        (diagnostic, "profile_to_representative", "observation"),
        (artifact, "artifact_profile_to_representative", "artifact_observation"),
    ):
        assert report["controls"] == full["controls"]
        assert report["certificate"] == cert
        representatives = cert[mapping]
        assert len(representatives) == len(full["rows"])
        rebuilt = json.loads(json.dumps(report["rows"]))
        for name, row in full["rows"].items():
            assert row[projection] == rebuilt[representatives[name]][projection], name
        assert len(rebuilt) == len(
            {
                json.dumps(row[projection], sort_keys=True)
                for row in full["rows"].values()
            }
        )

    def observed(*options: str) -> dict[str, Any]:
        result: dict[str, Any] = full["rows"][Profile("c", "-O2", options).name][
            "observation"
        ]
        return result

    refused = observed("-Wformat=0", "-Werror=format-security")
    assert refused["compile_exit"] == 1
    assert (
        refused["providers"]
        is refused["client"]
        is refused["probe_object_sha256"]
        is None
    )
    assert refused["diagnostics"][0]["option"] == "-Werror=format-security"
    assert refused["diagnostics"][0]["locations"] == []
    assert "ignored without" in refused["diagnostics"][0]["message"]

    enabled = observed("-Wformat=2")
    suppressed = observed("-Wformat=2", "-Wno-format-security")
    assert "-Wformat-security" in {
        item.get("option") for item in enabled["diagnostics"]
    }
    assert all(
        item.get("option") != "-Wformat-security" for item in suppressed["diagnostics"]
    )
    assert Counter(item["kind"] for item in enabled["diagnostics"])["note"] > 0
    assert enabled["providers"] == suppressed["providers"]
    assert enabled["client"] == {"original": [24, 126], "swapped": [34, 126]}
    assert enabled["checker"]["verdict"] == "BREAKING"
    assert [entry[0] for entry in enabled["checker"]["findings"]].count(
        "TYPE_FIELD_OFFSET_CHANGED"
    ) == 2
    for option in ("-Wformat-overflow", "-Wformat-truncation"):
        lower = observed(option + "=1")
        higher = observed(option + "=2")
        assert [row.get("option") for row in lower["diagnostics"]].count(
            option + "="
        ) == 1
        assert [row.get("option") for row in higher["diagnostics"]].count(
            option + "="
        ) == 2
        assert lower["providers"] == higher["providers"]

    controls = full["controls"]
    assert controls["public_comparisons"]["same_layout"]["verdict"] == "NO_CHANGE"
    assert controls["public_comparisons"]["reordered_layout"]["verdict"] == "BREAKING"
    assert all(result["exit"] == 1 for result in controls["out_of_range"].values())
