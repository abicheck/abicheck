"""Prove prefix map ordering and verify compact observation coverage."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.prefix_map_options import minimum_cover, projection
from abiforge.run.prefix_map_options import replay
from abiforge.run.single_factors import run


def test_joint_path_cover_needs_six_profiles():
    cover = minimum_cover()
    assert len(cover) == 16
    assert Counter(projection(profile) for profile in cover) == {
        ("original", "original"): 1,
        ("file", "file"): 7,
        ("original", "debug"): 1,
        ("macro", "original"): 1,
        ("file", "debug"): 4,
        ("macro", "debug"): 2,
    }
    assert len(set(cover.values())) == 6
    assert all(projection(profile) == projection(rep) for profile, rep in cover.items())
    assert (
        projection(("file", "macro"))
        == projection(("macro", "file"))
        == ("file", "file")
    )
    assert projection(("file", "debug")) != projection(("debug", "file"))

    canonical = minimum_cover(canonical=True)
    assert len(canonical) == 9
    assert len(set(canonical.values())) == 4
    assert projection(("canon", "file"), canonical=True) == ("file", "file")
    assert projection(("file", "canon"), canonical=True) == ("original", "original")


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_compact_prefix_maps_preserve_client_and_dwarf_paths(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        pytest.skip("requires Linux x86-64")
    for candidate in ("g++-14", "g++"):
        cc = which(candidate)
        if cc and run([cc, "-dumpfullversion"], None).stdout.strip() == "14.2.0":
            break
    else:
        pytest.skip("requires GCC 14.2.0")
    full = replay(tmp_path / "full", cc)
    compact = replay(tmp_path / "compact", cc, compact=True)
    assert full["certificate"] == compact["certificate"]
    assert (
        full["controls"]
        == compact["controls"]
        == {
            "macro_path": "/original/provider.cpp",
            "dwarf_path": "/original/provider.cpp",
        }
    )
    assert len(full["rows"]) == 16 and len(compact["rows"]) == 6
    for name, representative in full["certificate"][
        "profile_to_representative"
    ].items():
        assert (
            full["rows"][name]["observation"]
            == compact["rows"][representative]["observation"]
        ), name
    assert full["rows"]["file-debug-macro"]["observation"] == {
        "macro_path": "/file/provider.cpp",
        "dwarf_path": "/debug/provider.cpp",
        "dwarf_checker_verdict": "NO_CHANGE",
    }
    canonical_full = replay(tmp_path / "canonical-full", cc, canonical=True)
    canonical_compact = replay(
        tmp_path / "canonical-compact", cc, compact=True, canonical=True
    )
    assert len(canonical_full["rows"]) == 9 and len(canonical_compact["rows"]) == 4
    assert canonical_full["certificate"] == canonical_compact["certificate"]
    for name, representative in canonical_full["certificate"][
        "profile_to_representative"
    ].items():
        assert (
            canonical_full["rows"][name]["observation"]
            == canonical_compact["rows"][representative]["observation"]
        ), name
