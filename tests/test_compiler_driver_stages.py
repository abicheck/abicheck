"""Prove GCC stage precedence and preserve each artifact and continuation."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_driver_stages import PROFILES, minimum_cover, output_stage
from abiforge.run.compiler_driver_stages import replay


def test_five_distinct_stages_cover_every_ordered_subset():
    cover = minimum_cover()
    assert len(PROFILES) == len(set(PROFILES)) == 65
    assert set(cover) == set(PROFILES)
    assert Counter(output_stage(order) for order in cover) == {
        "preprocessed": 49,
        "none": 11,
        "assembly": 3,
        "ET_REL": 1,
        "ET_DYN": 1,
    }
    assert set(cover.values()) == {(), ("-E",), ("-S",), ("-c",), ("-fsyntax-only",)}
    assert all(
        output_stage(profile) == output_stage(rep) for profile, rep in cover.items()
    )


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_reference_and_compact_driver_replays_match(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not which(
        "g++"
    ):
        pytest.skip("requires GCC on Linux x86-64")
    full_dir, compact_dir = tmp_path / "full", tmp_path / "compact"
    full, compact = replay(full_dir), replay(compact_dir, compact=True)
    assert full["control_client_value"] == compact["control_client_value"] == 17
    assert full["certificate"] == compact["certificate"]
    assert len(full["rows"]) == 65 and len(compact["rows"]) == 5
    for directory, attempts, linked in ((full_dir, 65, 54), (compact_dir, 5, 4)):
        assert len(list(directory.glob("*/valid"))) == attempts
        assert len(list(directory.glob("*/malformed"))) == attempts
        assert len(list(directory.glob("*/valid/libstage_probe.so"))) == linked
    for name, representative in full["certificate"][
        "profile_to_representative"
    ].items():
        assert (
            full["rows"][name]["observation"]
            == compact["rows"][representative]["observation"]
        ), name

    observations = {name: row["observation"] for name, row in compact["rows"].items()}
    assert {name: row["valid"] for name, row in observations.items()} == {
        "link": ("ET_DYN", 0),
        "E": ("preprocessed", 0),
        "S": ("assembly", 0),
        "c": ("ET_REL", 0),
        "fsyntax-only": ("none", 0),
    }
    assert observations["E"]["malformed"] == ("preprocessed", 0)
    assert observations["fsyntax-only"] == {
        "valid": ("none", 0),
        "malformed": ("none", 1),
    }
    for name in ("link", "E", "S", "c"):
        assert observations[name]["continuation"] == {
            "client_value": 43,
            "checker_verdict": "NO_CHANGE",
        }
