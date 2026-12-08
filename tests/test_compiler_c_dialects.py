from __future__ import annotations

import json
import platform
from pathlib import Path
from shutil import which
from typing import Any

import pytest

from abiforge.model.compiler_c_dialects import (
    DIALECTS,
    GNU_INLINE,
    ISO_INLINE,
    NO_VARIADIC,
    PROFILES,
    VARIADIC,
    Profile,
)
from abiforge.run.compiler_c_dialects import replay
from abiforge.run.compiler_cxx_dialects import GCC_VERSION
from abiforge.run.single_factors import run


def test_c_dialect_and_inline_selectors_have_independent_precedence() -> None:
    assert len(DIALECTS) == 30
    assert len(PROFILES) == len(set(PROFILES)) == 2342
    assert DIALECTS["-std=c90"] == DIALECTS["--ansi"] == DIALECTS["-std=iso9899:1990"]
    assert DIALECTS["-std=c23"] == DIALECTS["-std=iso9899:2024"]
    profiles = set(PROFILES)
    for standard, dialect in DIALECTS.items():
        gnu = Profile((ISO_INLINE, standard, GNU_INLINE))
        iso = Profile((GNU_INLINE, standard, ISO_INLINE))
        assert {gnu, iso} <= profiles
        assert gnu.dialect == iso.dialect == dialect
        assert gnu.inline_mode == "gnu"
        assert iso.inline_mode == ("rejected" if dialect.pre_c99 else "iso")
        assert Profile(("--ansi", standard)).dialect == dialect
        assert Profile((standard, "--ansi")).dialect == DIALECTS["--ansi"]
    assert not DIALECTS["-std=c11"].has_typeof_keyword
    assert DIALECTS["-std=gnu11"].has_typeof_keyword
    assert DIALECTS["-std=c23"].has_typeof_keyword


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_c_dialect_schedules_match_complete_reference(tmp_path: Path) -> None:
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
    compact = replay(tmp_path / "compact schedule", cc, reference=full)
    artifacts = replay(
        tmp_path / "artifact schedule", cc, reference=full, artifacts_only=True
    )
    cert = full["certificate"]
    assert len(full["rows"]) == 2342
    assert len(compact["rows"]) == cert["minimum_replacements"] == 87
    assert len(artifacts["rows"]) == cert["minimum_artifact_replacements"] == 22
    assert (
        sum(
            row["observation"]["compile_exits"]["provider"]
            for row in full["rows"].values()
        )
        == 194
    )
    for report, mapping, projection in (
        (compact, "profile_to_representative", "observation"),
        (artifacts, "artifact_profile_to_representative", "artifact_observation"),
    ):
        assert report["controls"] == full["controls"]
        assert report["certificate"] == cert
        representatives = cert[mapping]
        assert set(representatives) == set(full["rows"])
        rebuilt = json.loads(json.dumps(report["rows"]))
        assert len(rebuilt) == len(
            {
                json.dumps(row[projection], sort_keys=True)
                for row in full["rows"].values()
            }
        )
        for name, row in full["rows"].items():
            assert row[projection] == rebuilt[representatives[name]][projection], name

    def observed(*flags: str) -> dict[str, Any]:
        result: dict[str, Any] = full["rows"][Profile(flags).name]["observation"]
        return result

    c90 = observed("-std=c90")
    assert c90 == observed("--ansi") == observed("-std=iso9899:1990")
    assert c90["execution"]["missing_symbol"] == "dialect_inline"
    assert c90["checker"]["verdict"] == "BREAKING"
    assert (
        observed("-std=iso9899:199409")["macros"]["values"]["__STDC_VERSION__"]
        == "199409L"
    )
    c23 = observed("-std=c23")
    assert c23 == observed("-std=iso9899:2024") == observed("-std=c2x")
    assert c23["execution"]["output"] == ["91", "12"]
    assert c23["checker"]["verdict"] == "NO_CHANGE"
    assert observed("-std=c23", "--ansi") == c90
    assert observed("--ansi", "-std=c23") == c23
    assert observed("-std=c23", GNU_INLINE)["execution"]["exit"] == 127
    assert observed("-std=c23", GNU_INLINE, ISO_INLINE) == c23
    assert observed("-std=c90", ISO_INLINE)["compile_exits"] == {
        "typeof": 1,
        "compat": 1,
        "provider": 1,
    }
    assert observed("-std=c90", ISO_INLINE, GNU_INLINE) == c90
    for standard in ("-std=c90", "-std=c11", "-std=c23"):
        assert observed(standard) == observed(standard, VARIADIC)
        assert observed(standard) == observed(standard, NO_VARIADIC)

    for standard, warning in (
        ("-std=c90", "c90-c99-compat"),
        ("-std=c99", "c99-c11-compat"),
        ("-std=c11", "c11-c23-compat"),
    ):
        message = observed(standard, f"-W{warning}")
        assert any(
            row.get("option") == f"-W{warning}"
            for row in message["diagnostics"]["compat"]["diagnostics"]
        )
        error = observed(standard, f"-Werror={warning}")
        assert error["compile_exits"]["compat"] == 1
        assert error["compile_exits"]["provider"] == 0
    nested = observed("-std=c90", "-Werror=c99-c11-compat", "-Wpedantic")
    assert nested["compile_exits"]["compat"] == 1
    assert nested["compile_exits"]["provider"] == 0
    roots = nested["diagnostics"]["compat"]["diagnostics"]
    assert all(root["kind"] == "warning" for root in roots)
    assert any(
        child["kind"] == "error" and child["option"] == "-Werror=c99-c11-compat"
        for root in roots
        for child in root["children"]
    )
    assert observed("-std=c11", "-Wc11-c2x-compat") == observed(
        "-std=c11", "-Wc11-c23-compat"
    )
    for severity in ("-Werror=", "-Wno-error="):
        rejected = observed("-std=c11", f"{severity}c11-c2x-compat")
        assert all(rejected["compile_exits"].values())
        assert "is not an option that controls warnings" in rejected["macros"]["stderr"]

    public = full["controls"]["public_comparisons"]
    assert public["gnu_inline"]["verdict"] == "BREAKING"
    assert public["c23_iso_inline"]["verdict"] == "NO_CHANGE"
