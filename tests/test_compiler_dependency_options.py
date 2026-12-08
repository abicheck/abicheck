"""Check GCC dependency precedence against emitted make rules and ELF artifacts."""

from __future__ import annotations

import platform
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_dependency_options import (
    PROFILES,
    Output,
    minimum_cover,
    output,
)
from abiforge.run.compiler_dependency_options import replay


def test_all_dependency_profiles_map_to_twelve_distinct_outputs():
    cover = minimum_cover()
    assert len(PROFILES) == len(set(PROFILES)) == 587
    assert set(cover) == set(PROFILES)
    assert len(set(cover.values())) == 12
    assert {output(profile) for profile in cover.values()} == {
        output(profile) for profile in PROFILES
    }
    assert all(
        output(profile) == output(representative)
        for profile, representative in cover.items()
    )
    assert output(("-MMD", "-M")) == Output("dependencies", True, "provider.d")
    assert output(("-MFexplicit.d", "-M", "-MM")) == Output(
        "dependencies", False, "explicit.d"
    )
    assert output(("-MF",)) == Output("driver-error", False, None)


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_dependency_reference_and_compact_replays_match(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not which(
        "g++"
    ):
        pytest.skip("requires GCC on Linux x86-64")
    full_dir, compact_dir = tmp_path / "full", tmp_path / "compact"
    full, compact = replay(full_dir), replay(compact_dir, compact=True)
    assert full["control_client_value"] == compact["control_client_value"] == 17
    assert full["certificate"] == compact["certificate"]
    assert len(full["rows"]) == 587 and len(compact["rows"]) == 12
    for directory, attempts in ((full_dir, 587), (compact_dir, 12)):
        assert len(list(directory.glob("*/valid/provider.cpp"))) == attempts
        assert len(list(directory.glob("*/malformed/provider.cpp"))) == attempts
    for name, representative in full["certificate"][
        "profile_to_representative"
    ].items():
        assert (
            full["rows"][name]["observation"]
            == compact["rows"][representative]["observation"]
        ), name

    observed = {name: row["observation"] for name, row in full["rows"].items()}
    assert observed["MF"]["valid"] == {"exit": 1, "artifacts": {}}
    assert observed["MMD"]["valid"]["artifacts"]["provider.so"] == ("ET_DYN",)
    assert observed["MMD"]["comparison"] == {
        "client_value": 43,
        "checker_verdict": "NO_CHANGE",
    }
    side_file = observed["MMD"]["malformed"]["artifacts"]["provider.d"]
    assert (
        side_file[:2] == ("depfile", "provider.so")
        and "system/fixture_system.hpp" not in side_file
    )
    combination = observed["MMD+M"]["malformed"]
    assert combination["exit"] == 0 and combination["artifacts"]["provider.so"] == (
        "empty",
    )
    assert "system/fixture_system.hpp" in combination["artifacts"]["provider.d"]
    assert observed["MFexplicit.d+MM"] == observed["MM+MF"]
