from __future__ import annotations

import json
import platform
from pathlib import Path
from shutil import which
from typing import Any

import pytest

from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.model.compiler_enum_widths import ENUM, PROFILES, RETIRED, WCHAR, Profile
from abiforge.run.compiler_enum_widths import replay
from abiforge.run.single_factors import run


def test_enum_and_wchar_widths_follow_independent_ordered_switches() -> None:
    assert len(PROFILES) == len(set(PROFILES)) == 1876
    profiles = set(PROFILES)
    for standard in ("c11", "c23", "c++17", "c++20"):
        for optimization in ("-O0", "-O2"):
            enum = Profile(standard, optimization, (WCHAR, ENUM))
            wchar = Profile(standard, optimization, (WCHAR, "-fno-short-enums"))
            natural = Profile(standard, optimization, (WCHAR, "-fno-short-wchar"))
            assert {enum, wchar, natural} <= profiles
            assert enum.packet == (6, 2, 1, 2, 4)
            assert wchar.packet == (12, 4, 4, 8, 10)
            assert natural.packet == (16, 4, 4, 8, 12)
            assert enum.enum_shapes["ByteRange"] == (1, 8)
            assert enum.enum_shapes["AboveByte"] == (2, 7)
            assert enum.enum_shapes["ShortRange"] == (2, 7)
            assert enum.enum_shapes["AboveShort"] == (4, 7)
            assert enum.enum_shapes["SignedByte"] == (1, 6)
            assert enum.enum_shapes["BelowSignedByte"] == (2, 5)
            assert enum.enum_shapes.get("FixedEnum") == (
                None if standard == "c11" else (4, 7)
            )


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_enum_width_schedules_match_complete_reference(tmp_path: Path) -> None:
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
    assert len(full["rows"]) == 1876
    assert len(diagnostic["rows"]) == cert["minimum_replacements"] == 285
    assert len(artifact["rows"]) == cert["minimum_artifact_replacements"] == 52
    assert (
        sum(
            row["observation"]["compile_exits"]["probe"]
            for row in full["rows"].values()
        )
        == 677
    )
    assert all(
        row["observation"]["compile_exits"]["provider"] == 0
        for row in full["rows"].values()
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
        full_signatures = {
            json.dumps(row[projection], sort_keys=True) for row in full["rows"].values()
        }
        assert len(rebuilt) == len(full_signatures)
        for name, row in full["rows"].items():
            assert row[projection] == rebuilt[representatives[name]][projection], name

    def observed(standard: str, *flags: str) -> dict[str, Any]:
        result: dict[str, Any] = full["rows"][Profile(standard, "-O2", flags).name][
            "observation"
        ]
        return result

    for standard in ("c11", "c23", "c++17", "c++20"):
        default = observed(standard)
        both = observed(standard, ENUM, WCHAR)
        widened = observed(standard, ENUM, "-fno-short-enums")
        assert widened == default
        assert default["client"][7:] == [4, 2147483647, 16, 4, 4, 8, 12, 0x12345, 109]
        assert both["client"][7:] == [2, 65535, 6, 2, 1, 2, 4, 0x2345, 59]
        measured = both["provider"]
        for layer in ("object", "library"):
            assert measured[layer]["enums"]["ByteRange"] == [1, 8]
            assert measured[layer]["enums"]["SignedByte"] == [1, 6]
            assert measured[layer]["enums"].get("FixedEnum") == (
                None if standard == "c11" else [4, 7]
            )
            assert measured[layer]["packet"]["offsets"]["letter"] == 2
            assert measured[layer]["wchar"] == [2, 7]
        assert default["checker"]["verdict"] == "NO_CHANGE"
        assert both["checker"]["verdict"] == "BREAKING"
        assert {
            name
            for kind, name, impact in both["checker"]["findings"]
            if kind == "ENUM_UNDERLYING_SIZE_CHANGED" and impact == "BREAKING"
        } == {"ByteRange", "AboveByte", "ShortRange", "SignedByte", "BelowSignedByte"}

    for standard in ("c11", "c23"):
        warn = observed(standard, "-Wenum-int-mismatch")
        promote = observed(standard, "-Werror=enum-int-mismatch")
        short = observed(standard, ENUM, "-Wno-enum-int-mismatch")
        assert warn["probe"]["diagnostics"][0]["option"] == "-Wenum-int-mismatch"
        assert (
            promote["compile_exits"]
            == short["compile_exits"]
            == {
                "probe": 1,
                "provider": 0,
            }
        )
        assert (
            promote["probe"]["diagnostics"][0]["option"] == "-Werror=enum-int-mismatch"
        )
        error = short["probe"]["diagnostics"][0]
        assert error["kind"] == "error" and "option" not in error

    old_cpp = observed("c++17")
    new_cpp = observed("c++20")
    for warning in (
        "-Wdeprecated-enum-enum-conversion",
        "-Wdeprecated-enum-float-conversion",
    ):
        assert all(d.get("option") != warning for d in old_cpp["probe"]["diagnostics"])
        assert any(d.get("option") == warning for d in new_cpp["probe"]["diagnostics"])
    wrong_language = observed("c++20", ENUM, "-Werror=enum-int-mismatch")
    assert wrong_language["compile_exits"] == {"probe": 0, "provider": 0}
    assert "not valid for C++" in wrong_language["probe"]["driver_diagnostics"][0]
    legacy = observed("c11", RETIRED)
    assert "is no longer supported" in legacy["probe"]["driver_diagnostics"][0]
    assert legacy["provider"] == observed("c11")["provider"]

    comparisons = full["controls"]["public_comparisons"]
    assert {name: row["verdict"] for name, row in comparisons.items()} == {
        "enum_only": "BREAKING",
        "wchar_only": "BREAKING",
        "both_widths": "BREAKING",
        "retired_switch": "NO_CHANGE",
    }
