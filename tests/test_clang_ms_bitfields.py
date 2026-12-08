"""Check Clang's 268 profiles and independent Linux L2 schedule rebuilds."""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
from pathlib import Path
from shutil import which
from typing import Any

import pytest

from abiforge.model.clang_ms_bitfields import MS, NO_MS, PACK_ONE, PROFILES, Profile


def test_clang_bitfield_model_distinguishes_storage_units_and_zero_width_barriers() -> (
    None
):
    assert len(PROFILES) == len({profile.name for profile in PROFILES}) == 268
    default = Profile("c11", "-O2", ()).layouts()
    microsoft = Profile("c11", "-O2", (MS,)).layouts()
    packed = Profile("c11", "-O2", (PACK_ONE,)).layouts()
    packed_microsoft = Profile("c11", "-O2", (PACK_ONE, MS)).layouts()
    assert default["Mixed"].offsets == {"first": 0, "second": 3, "tail": 8}
    assert microsoft["Mixed"].offsets == {"first": 0, "second": 32, "tail": 64}
    assert packed_microsoft["Mixed"].offsets == {"first": 0, "second": 8, "tail": 40}
    assert packed["BitBarrier"].align == 8
    assert packed_microsoft["BitBarrier"].align == 32
    assert default["ScalarControl"] == microsoft["ScalarControl"]
    assert Profile("c11", "-O2", (MS, PACK_ONE, NO_MS)).layouts() == packed


@pytest.mark.integration
def test_clang_bitfield_cli_rebuilds_the_minimum_observation_classes(
    tmp_path: Path,
) -> None:
    compiler = which("clang-19")
    if (
        (platform.system(), platform.machine()) != ("Linux", "x86_64")
        or compiler is None
        or not all(which(tool) for tool in ("nm", "strip"))
    ):
        pytest.skip("requires Linux x86-64, clang-19 and GNU binutils")

    def run(mode: str, *args: str) -> dict[str, Any]:
        receipt = tmp_path / f"{mode}.json"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "abiforge.run.clang_ms_bitfields",
                str(receipt),
                "--cc",
                compiler,
                *args,
            ],
            check=True,
            timeout=460,
            env={**os.environ, "XDG_CACHE_HOME": str(tmp_path / f"{mode}-cache")},
        )
        result: dict[str, Any] = json.loads(receipt.read_text(encoding="utf-8"))
        return result

    full = run("reference")
    reference = str(tmp_path / "reference.json")
    compact = run("compact", "--reference", reference)
    artifacts = run("artifacts", "--reference", reference, "--artifacts")
    assert len(artifacts["rows"]) < len(compact["rows"]) < len(full["rows"]) == 268
    for report, mapping, lens in (
        (compact, "profile_to_representative", "observation"),
        (artifacts, "artifact_profile_to_representative", "artifact_observation"),
    ):
        assert report["certificate"] == full["certificate"]
        assert report["controls"] == full["controls"]
        cover = report["certificate"][mapping]
        assert cover.keys() == full["rows"].keys()
        assert set(cover.values()) == report["rows"].keys()
        assert len(report["rows"]) == len(
            {json.dumps(row[lens], sort_keys=True) for row in full["rows"].values()}
        )
        for name, row in full["rows"].items():
            assert row[lens] == report["rows"][cover[name]][lens], name

    for standard in ("c11", "c++17"):
        original = full["rows"][Profile(standard, "-O2", ()).name]["observation"]
        control = full["rows"][Profile(standard, "-O2", (MS, NO_MS)).name][
            "observation"
        ]
        assert original == control
        changed = full["rows"][Profile(standard, "-O2", (MS,)).name]["observation"]
        assert changed["frozen_client"]["Mixed"]["size"] == 12
        assert changed["llvm_calls"]["Mixed"] == ["{ i64, i8 }", ["i64", "i8"], False]
        assert changed["l2_matched_flags"]["verdict"] == "BREAKING"
        assert changed["l2_default_flags"] == {"verdict": "NO_CHANGE", "findings": []}
