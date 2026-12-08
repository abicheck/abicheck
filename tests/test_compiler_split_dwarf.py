"""Verify GCC compression precedence and minimal split-DWARF schedules."""

from __future__ import annotations

import platform
import subprocess
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_split_dwarf import Profile, minimum_cover
from abiforge.run.compiler_split_dwarf import replay


def test_split_dwarf_model_preserves_forwarded_compression_order():
    joint = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    assert len(joint) == len(artifacts) == 370
    assert len(set(joint.values())) == 28
    assert len(set(artifacts.values())) == 12
    plain = Profile(5, (), ())
    zlib_then_none = Profile(5, (), ("-gz=zlib", "-gz=none"))
    none_then_zlib = Profile(5, (), ("-gz=none", "-gz=zlib"))
    assert (
        zlib_then_none.compression_route
        == none_then_zlib.compression_route
        == ("zlib", "none")
    )
    assert joint[zlib_then_none] == joint[none_then_zlib] != joint[plain]
    assert artifacts[zlib_then_none] == artifacts[none_then_zlib] == artifacts[plain]
    assert Profile(5, (), ("-gz", "-gno-z")).compression_route == ()


@pytest.mark.abiforge_full
@pytest.mark.integration
@pytest.mark.known_gap_canary
def test_rebuild_split_dwarf_schedules_against_all_ordered_profiles(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm", "readelf", "objcopy")
    ):
        pytest.skip("requires native Linux x86-64 GCC and GNU binutils")
    routes = {
        flag: subprocess.run(
            ["g++", "-###", "-g", flag, "-shared", "-x", "c++", "-"],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        for flag in ("-gz=zstd", "-gz=zlib-gnu")
    }
    if (
        routes["-gz=zstd"].returncode
        or "--compress-debug-sections=zstd" not in routes["-gz=zstd"].stderr
    ):
        pytest.skip("requires GCC with Zstandard forwarding")
    if (
        routes["-gz=zlib-gnu"].returncode
        or "--compress-debug-sections=zlib-gnu" in routes["-gz=zlib-gnu"].stderr
    ):
        pytest.skip("requires the measured GCC route for the legacy spelling")
    full = replay(tmp_path / "reference")
    compact = replay(tmp_path / "compiler routes", compact=True)
    artifacts = replay(tmp_path / "artifacts", artifacts_only=True)
    assert full["certificate"] == compact["certificate"] == artifacts["certificate"]
    assert (
        full["controls"]
        == compact["controls"]
        == artifacts["controls"]
        == {"original_client": 61}
    )
    assert [len(report["rows"]) for report in (full, compact, artifacts)] == [
        370,
        28,
        12,
    ]
    cert = full["certificate"]
    for name, row in full["rows"].items():
        joint_rep = cert["profile_to_representative"][name]
        artifact_rep = cert["artifact_profile_to_representative"][name]
        assert row["observation"] == compact["rows"][joint_rep]["observation"], name
        assert (
            row["artifact_observation"]
            == artifacts["rows"][artifact_rep]["artifact_observation"]
        ), name
        assert row["observation"]["client"] == {"original": 61, "swapped": 62}
    verdicts = Counter(
        row["observation"]["checker"]["verdict"] for row in full["rows"].values()
    )
    assert verdicts == {"BREAKING": 156, "NO_CHANGE": 104, "REFUSED": 110}
    for version in (4, 5):
        split = full["rows"][f"dwarf{version}---gsplit-dwarf---gz=zlib"]["observation"]
        assert split["sidecar_linkage"]["present"] == ["left.dwo", "right.dwo"]
        assert split["sidecar_linkage"]["omitted"] == []
        assert (
            split["sidecar_linkage"]["checker_with_replacement_sidecars_omitted"][
                "verdict"
            ]
            == "NO_CHANGE"
        )
        assert split["original"]["sidecars"]["left.dwo"]["fields"] == {
            "left_sentinel": 0,
            "right_sentinel": 4,
        }
        assert split["swapped"]["sidecars"]["left.dwo"]["fields"] == {
            "left_sentinel": 4,
            "right_sentinel": 0,
        }
        compressed = full["rows"][f"dwarf{version}--default---gz=zstd"]["observation"]
        assert compressed["checker"]["after_decompression"]["verdict"] == "BREAKING"
