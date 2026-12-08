"""Verify GCC dependency rules using both emitted text and GNU Make."""

from __future__ import annotations

import platform
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_dependency_rules import (
    PROFILES,
    QUOTED_TARGET,
    minimum_cover,
)
from abiforge.run.compiler_dependency_rules import replay
from abiforge.run.single_factors import run


def test_dependency_decorations_cover_driver_errors_and_every_order():
    cover = minimum_cover()
    assert len(PROFILES) == len(set(PROFILES)) == len(cover) == 260
    assert len(set(cover.values())) == 49
    assert len({rep for profile, rep in cover.items() if profile.rejected}) == 1
    assert all(
        (profile.mode, set(profile.decorations)) == (rep.mode, set(rep.decorations))
        for profile, rep in cover.items()
        if not profile.rejected
    )


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_dependency_rules_preserve_make_and_client_observations(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not which(
        "g++"
    ):
        pytest.skip("requires GCC on Linux x86-64")
    make = which("make")
    if not make or "GNU Make" not in run([make, "--version"], None).stdout:
        pytest.skip("requires GNU Make")
    full, compact = (
        replay(tmp_path / "full"),
        replay(tmp_path / "compact", compact=True),
    )
    assert full["control_client_value"] == compact["control_client_value"] == 17
    assert full["certificate"] == compact["certificate"]
    assert len(full["rows"]) == 260 and len(compact["rows"]) == 49
    for name, representative in full["certificate"][
        "profile_to_representative"
    ].items():
        assert (
            full["rows"][name]["observation"]
            == compact["rows"][representative]["observation"]
        ), name

    obs = {row: data["observation"] for row, data in full["rows"].items()}
    assert obs["MM+MG"]["missing"]["make_exit"] == {"provider.o": 2}
    generated = obs["MM+MG+MP"]["missing"]
    assert generated["phony"] == ["local.hpp:", "generated.hpp:"]
    assert generated["make_exit"] == {"provider.o": 0}
    quoted = obs["MMD+MQ+MT+MP"]["present"]
    assert quoted["targets"] == r"extra.o space\ \#$$target.o"
    assert quoted["make_exit"] == {"extra.o": 0, QUOTED_TARGET: 0}
    assert obs["MMD+MQ+MT+MP"] == obs["MMD+MT+MQ+MP"]
    assert obs["MMD+MQ+MT+MP"]["comparison"] == {
        "client_value": 43,
        "checker_verdict": "NO_CHANGE",
    }
    assert obs["MMD+MG"]["present"] == {
        "exit": 1,
        "error": "invalid-generation-mode",
        "primary": "none",
    }
    assert sum("comparison" in entry for entry in obs.values()) == 32
