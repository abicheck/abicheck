"""Check the separate minimum schedules for a call and its build data."""

from __future__ import annotations

import platform
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.machine_abi_options import PROFILES, minimum_cover
from abiforge.run.machine_abi_options import replay


def test_machine_abi_minima_distinguish_client_and_build_evidence():
    runtime = minimum_cover(runtime_only=True)
    joint = minimum_cover(runtime_only=False)
    assert set(runtime) == set(joint) == set(PROFILES)
    assert {r.register_result() for r in runtime.values()} == {1234, 4356}
    assert len(set(runtime.values())) == 2
    assert {(r.abi, r.accumulate) for r in joint.values()} == {
        ("sysv", True),
        ("sysv", False),
        ("ms", True),
        ("ms", False),
    }
    assert len(set(joint.values())) == 4


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_compact_machine_abi_replays_preserve_their_observations(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        pytest.skip("requires native Linux x86-64")
    if not which("g++") or not which("nm"):
        pytest.skip("requires GCC and GNU nm")
    full = replay(tmp_path / "full")
    joint = replay(tmp_path / "joint", compact=True)
    runtime = replay(tmp_path / "runtime", compact=True, runtime_only=True)
    assert full["control"] == joint["control"] == runtime["control"] == 1234
    assert len(full["rows"]) == 8
    assert len(joint["rows"]) == 4
    assert len(runtime["rows"]) == 2
    assert {
        row["observation"]["register_result"] for row in runtime["rows"].values()
    } == {1234, 4356}
    assert all(
        "build_checker" not in row["observation"] for row in runtime["rows"].values()
    )
    by_joint = joint["certificate"]["profile_to_representative"]
    by_runtime = runtime["certificate"]["profile_to_representative"]
    for name, row in full["rows"].items():
        observation = row["observation"]
        assert observation == joint["rows"][by_joint[name]]["observation"], name
        assert {
            k: v for k, v in observation.items() if k != "build_checker"
        } == runtime["rows"][by_runtime[name]]["observation"], name
    ms = joint["rows"]["ms-stack1-O0"]["observation"]
    assert ms == {
        "register_result": 4356,
        "binary_verdict": "NO_CHANGE",
        "build_checker": {
            "verdict": "COMPATIBLE_WITH_RISK",
            "findings": [
                (
                    "ABI_RELEVANT_BUILD_FLAG_CHANGED",
                    "build-option:-mabi",
                    "-mabi=sysv",
                    "-mabi=ms",
                )
            ],
        },
    }
    sysv_frame = joint["rows"]["sysv-stack0-O0"]["observation"]
    assert sysv_frame["register_result"] == 1234
    assert len(sysv_frame["build_checker"]["findings"]) == 2
