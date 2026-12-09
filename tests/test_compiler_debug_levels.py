"""Verify GCC's ordered debug-level schedules against the reference grid."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_debug_levels import DebugSettings, Profile, minimum_cover
from abiforge.run.compiler_debug_levels import replay


def test_debug_levels_model_preserves_overrides_and_inactive_width():
    exact = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    assert len(exact) == len(artifacts) == 505
    assert len(set(exact.values())) == 32
    assert len(set(artifacts.values())) == 25
    quiet_last = Profile(("-gdwarf-4", "-g0"), ("-gdwarf64",))
    quiet_first = Profile(("-g0", "-gdwarf-4"), ("-gdwarf64",))
    assert quiet_last.settings(5) == DebugSettings(4, 0, 64)
    assert quiet_first.settings(5) == DebugSettings(4, 2, 64)
    assert exact[quiet_last] != exact[Profile((), ())]
    assert artifacts[quiet_last] == artifacts[Profile((), ())]
    verbose_first = Profile(("-g3", "-gdwarf-2"), ("-gdwarf64", "-gdwarf32"))
    assert verbose_first.settings(5) == DebugSettings(2, 3, 32)
    assert Profile(("-gdwarf-3", "-gdwarf"), ()).settings(5) == DebugSettings(3, 2, 32)


@pytest.mark.abiforge_full
@pytest.mark.integration
@pytest.mark.known_gap_canary
def test_rebuild_debug_level_schedules_against_all_ordered_flags(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm", "readelf")
    ):
        pytest.skip("requires native Linux x86-64 GCC and GNU binutils")
    full = replay(tmp_path / "full")
    compact = replay(tmp_path / "compact schedule", compact=True)
    artifacts = replay(tmp_path / "artifact schedule", artifacts_only=True)
    assert full["certificate"] == compact["certificate"] == artifacts["certificate"]
    assert full["controls"] == compact["controls"] == artifacts["controls"]
    assert full["controls"]["original_client"] == 27
    public = full["controls"]["public_comparisons"]
    assert public["no_debug"] == {
        "exit": 1,
        "verdict": "UNCONFIRMED",
        "evidence_tier": "elf_only",
        "changes": [],
    }
    assert public["limited_debug"] == {
        "exit": 0,
        "verdict": "NO_CHANGE",
        "evidence_tier": "dwarf_aware",
        "changes": [],
    }
    assert public["normal_debug"]["changes"].count("type_field_offset_changed") == 2
    assert public["normal_debug"]["exit"] == 4
    same_layout = public["reduced_debug_same_layout"]
    assert same_layout["exit"] == 4 and same_layout["verdict"] == "BREAKING"
    assert {"type_removed", "func_return_changed", "func_params_changed"} <= set(
        same_layout["changes"]
    )
    assert [len(report["rows"]) for report in (full, compact, artifacts)] == [
        505,
        32,
        25,
    ]
    for name, row in full["rows"].items():
        joint_rep = full["certificate"]["profile_to_representative"][name]
        artifact_rep = full["certificate"]["artifact_profile_to_representative"][name]
        assert row["observation"] == compact["rows"][joint_rep]["observation"], name
        assert (
            row["artifact_observation"]
            == artifacts["rows"][artifact_rep]["artifact_observation"]
        ), name
        assert row["observation"]["client"] == {"original": 27, "swapped": 72}
    assert Counter(
        row["observation"]["checker"]["verdict"] for row in full["rows"].values()
    ) == {"BREAKING": 400, "NO_CHANGE": 105}
    quiet = full["rows"]["-gdwarf-4+-g0---gdwarf64"]["observation"]
    assert quiet["compiler_settings"] == {"version": 4, "width": 64}
    assert quiet["swapped"]["linked"]["debug_sections"] == {}
    minimal = full["rows"]["-gdwarf-4+-g1---gdwarf64"]["observation"]
    assert ".debug_line" in minimal["swapped"]["linked"]["debug_sections"]
    assert minimal["swapped"]["linked"]["field_offsets"] == {}
    verbose = full["rows"]["-g3+-gdwarf-2---gdwarf64"]["observation"]
    assert verbose["swapped"]["linked"]["dwarf_width"] == 64
    assert verbose["swapped"]["linked"]["dwarf_version"] == 2
    assert verbose["swapped"]["linked"]["macro_marker"] == 37
    assert verbose["swapped"]["linked"]["field_offsets"] == {
        "left_sentinel": 4,
        "right_sentinel": 0,
    }
