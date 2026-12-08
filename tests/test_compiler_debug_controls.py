"""Verify GCC debug control and legacy option schedules with exact artifacts."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_debug_controls import Profile, minimum_cover
from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.run.compiler_debug_controls import replay
from abiforge.run.single_factors import run


def test_gdb_debug_controls_classify_late_toggling_and_hidden_columns():
    joint = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    assert len(joint) == len(artifacts) == 1435
    assert len(set(joint.values())) == 16
    assert len(set(artifacts.values())) == 13
    assert Profile(("-ggdb3", "-gtoggle", "-gtoggle")).settings.level == 0
    assert Profile(("-ggdb3", "-gtoggle", "-gno-toggle")).settings.level == 3
    assert Profile(("-ggdb1", "-g")).settings.level == 2
    assert Profile(("-g", "-ggdb1")).settings.level == 1
    baseline = Profile(())
    hidden_columns = Profile(("-gno-column-info",))
    assert joint[baseline] != joint[hidden_columns]
    assert artifacts[baseline] == artifacts[hidden_columns]


def test_legacy_debug_model_preserves_driver_and_frontend_failures():
    joint = minimum_cover(legacy=True)
    artifacts = minimum_cover(legacy=True, artifacts_only=True)
    assert len(joint) == len(artifacts) == 516
    assert len(set(joint.values())) == 159
    assert len(set(artifacts.values())) == 7
    before_dwarf = Profile(("-gvms", "-gdwarf-4"))
    after_dwarf = Profile(("-gdwarf-4", "-gvms"))
    assert artifacts[before_dwarf] != artifacts[after_dwarf]
    assert Profile(("-gvms", "-g0")).rejection is None
    assert Profile(("-g0", "-gvms")).rejection == (
        "frontend",
        "target system does not support the 'vms' debug format",
    )
    retired = Profile(("-gcoff", "-g2", "-w"))
    assert joint[retired] == joint[Profile(("-gcoff", "-g2", "-Werror"))]
    assert artifacts[retired] == artifacts[Profile(("-g2",))]


@pytest.mark.abiforge_full
@pytest.mark.integration
@pytest.mark.parametrize(
    "legacy", (False, True), ids=("debug-controls", "legacy-formats")
)
def test_debug_control_schedules_match_full_grid(tmp_path: Path, legacy: bool):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("nm", "readelf")
    ):
        pytest.skip("requires Linux x86-64 and GNU binutils")
    for candidate in ("g++", "g++-14"):
        cc = which(candidate)
        if cc and run([cc, "-dumpfullversion"], None).stdout.strip() == GCC_VERSION:
            break
    else:
        pytest.skip(f"requires GCC {GCC_VERSION}")
    full = replay(tmp_path / "reference", cc, legacy=legacy)
    compact = replay(tmp_path / "compiler schedule", cc, compact=True, legacy=legacy)
    artifacts = replay(
        tmp_path / "artifact schedule", cc, artifacts_only=True, legacy=legacy
    )
    assert [len(r["rows"]) for r in (full, compact, artifacts)] == (
        [516, 159, 7] if legacy else [1435, 16, 13]
    )
    assert full["certificate"] == compact["certificate"] == artifacts["certificate"]
    assert full["controls"] == compact["controls"] == artifacts["controls"]
    assert full["controls"]["original_client"] == 27
    cert = full["certificate"]
    results: Counter[str] = Counter()
    warnings: Counter[tuple[int, int]] = Counter()
    for name, row in full["rows"].items():
        actual = row["observation"]
        artifact = row["artifact_observation"]
        assert (
            actual
            == compact["rows"][cert["profile_to_representative"][name]]["observation"]
        ), name
        assert (
            artifact
            == artifacts["rows"][cert["artifact_profile_to_representative"][name]][
                "artifact_observation"
            ]
        ), name
        original, swapped = artifact["original"], artifact["swapped"]
        assert original["exit"] == swapped["exit"], name
        assert actual["warnings"]["original"] == actual["warnings"]["swapped"], name
        warnings[original["exit"], len(actual["warnings"]["original"])] += 1
        if original["exit"]:
            assert artifact["client"] is artifact["checker"] is None, name
            assert original["object"] is swapped["object"] is None, name
            assert original["linked"] is swapped["linked"] is None, name
            assert original["rejection"] == swapped["rejection"], name
            phase = original["rejection"]["phase"]
            assert actual["frontend_selected"] == (phase == "frontend"), name
            results[phase] += 1
        else:
            assert artifact["client"] == {"original": 27, "swapped": 72}, name
            results[artifact["checker"]["verdict"]] += 1

    public = full["controls"]["public_comparisons"]
    if legacy:
        assert sum(results.values()) == 516
        assert results["driver"] == 12 and results["frontend"] == 56
        assert warnings == {
            (0, 0): 24,
            (0, 1): 312,
            (0, 2): 112,
            (1, 0): 36,
            (1, 1): 32,
        }
        assert public["retired_without_dwarf"] == {
            "exit": 1,
            "verdict": "UNCONFIRMED",
            "changes": [],
        }
        assert public["retired_with_dwarf"]["exit"] == 4
        assert (
            public["retired_with_dwarf"]["changes"].count("type_field_offset_changed")
            == 2
        )
        warned = full["rows"][Profile(("-gcoff", "-g2", "-w")).name]["observation"]
        assert warned["warnings"]["original"][0].endswith(
            "switch '-gcoff' is no longer supported"
        )
    else:
        assert results == {"BREAKING": 617, "NO_CHANGE": 818}
        assert warnings == {(0, 0): 1435}
        assert full["controls"]["invalid_gdb_level"]["exit"] == 1
        assert public["toggle_removes_layout"] == {
            "exit": 1,
            "verdict": "UNCONFIRMED",
            "changes": [],
        }
        assert public["toggle_enables_layout"]["exit"] == 4
        assert (
            public["toggle_enables_layout"]["changes"].count(
                "type_field_offset_changed"
            )
            == 2
        )
        assert public["columns_same_layout"] == {
            "exit": 0,
            "verdict": "NO_CHANGE",
            "changes": [],
        }
        default = full["rows"][Profile(("-ggdb",)).name]["artifact_observation"][
            "original"
        ]["linked"]
        hidden = full["rows"][Profile(("-ggdb", "-gno-column-info")).name][
            "artifact_observation"
        ]["original"]["linked"]
        assert (default["declaration_columns"], default["line_column_changes"]) == (
            5,
            5,
        )
        assert (hidden["declaration_columns"], hidden["line_column_changes"]) == (0, 0)
        assert (
            default["field_offsets"]
            == hidden["field_offsets"]
            == {"left_sentinel": 0, "right_sentinel": 4}
        )
