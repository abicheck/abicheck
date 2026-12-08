"""Verify both minimum schedules against every LTO parameter profile."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_lto_parameters import (
    LEVELS,
    PARTITION_ORDERS,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_lto_parameters import replay


def test_lto_partition_model_preserves_monolithic_selection_in_both_orders():
    assert len(LEVELS) == 21
    assert len(PARTITION_ORDERS) == 26
    cover = minimum_cover()
    decoded = minimum_cover(decoded=True)
    assert len(cover) == len(decoded) == 546
    assert len(set(cover.values())) == 84
    assert len(set(decoded.values())) == 4
    assert Profile(0, ("none", "max")).ltrans_invocations == 0
    assert Profile(0, ("max", "none")).ltrans_invocations == 0
    assert Profile(0, ("max", "1to1")).ltrans_invocations == 3
    assert Profile(0, ("1to1", "max")).ltrans_invocations == 6


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_lto_parameter_reference_matches_both_independent_replays(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm", "zstd")
    ):
        pytest.skip("requires GCC, GNU binutils and zstd on Linux x86-64")
    full = replay(tmp_path / "full")
    exact = replay(tmp_path / "compact with spaces", compact=True)
    decoded = replay(tmp_path / "decoded", decoded=True)
    assert full["certificate"] == exact["certificate"] == decoded["certificate"]
    assert [report["control_client_exit"] for report in (full, exact, decoded)] == [
        47
    ] * 3
    assert [len(report["rows"]) for report in (full, exact, decoded)] == [546, 84, 4]
    rows = full["rows"]
    for name, rep in full["certificate"]["profile_to_representative"].items():
        assert rows[name]["observation"] == exact["rows"][rep]["observation"], name
    for name, rep in full["certificate"]["decoded_profile_to_representative"].items():
        observation = rows[name]["observation"]
        reference = decoded["rows"][rep]["observation"]
        assert observation["linked"] == reference["linked"], name
        assert {
            unit: obj["decoded_sections"]
            for unit, obj in observation["objects"].items()
        } == {
            unit: obj["decoded_sections"] for unit, obj in reference["objects"].items()
        }, name
    assert Counter(
        row["observation"]["linked"]["ltrans_invocations"] for row in rows.values()
    ) == {0: 189, 1: 189, 3: 84, 6: 84}
    assert len({row["observation"]["linked"]["sha256"] for row in rows.values()}) == 3

    probe = rows["0--none+max"]
    assert probe["forwarded_partitions"] == [
        ("-flto-partition=none", "-flto-partition=max")
    ]
    assert probe["observation"]["linked"]["monolithic_invocations"] == 1
    assert probe["observation"]["linked"]["checker_verdict"] == "NO_CHANGE"
    default = rows["default--default"]["observation"]["objects"]["api"]
    explicit = rows["0--default"]["observation"]["objects"]["api"]
    assert default["sha256"] != explicit["sha256"]
    assert default["decoded_sections"] == explicit["decoded_sections"]
    for report in (full, exact, decoded):
        assert [control["flags"] for control in report["rejections"]] == [
            ("-flto-compression-level=-1",),
            ("-flto-compression-level=20",),
            ("-flto-partition=unknown",),
            ("-flto-partition=unknown", "-flto-partition=one"),
            ("-flto-partition=one", "-flto-partition=unknown"),
        ]
        assert all(control["exit"] != 0 for control in report["rejections"])
