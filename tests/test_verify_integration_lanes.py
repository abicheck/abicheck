# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The integration lanes: ``integration.yml``, ``sycl.yml`` and the
``scripts/verify.py`` steps they run (see ``test_verify_profiles.py``)."""

from __future__ import annotations

import json
import re
import subprocess
import sys

import _yaml_fast
import pytest
from test_verify_profiles import ROOT, _read, _step, verify

#: The lanes integration.yml and sycl.yml own. Each one is a verify.py step, so CI and a
#: local `--profile full --only <step>` run one definition rather than two.
_INTEGRATION_WORKFLOW_STEPS = {
    "bazel",
    "integration",
    "integration-platform",
    "standalone-module-coverage",
    "c-abi-linux",
    "intel-fortran-module",
    "native-compare",
    "msvc",
    "libabigail-parity",
    "abicc-parity",
    "demo-libz",
    "sycl",
    "abiforge-targets",
}


def test_integration_workflow_routes_every_lane_through_verify_py() -> None:
    """The integration lanes used to be inline pytest lines in ci.yml that
    had drifted from verify.py's own `integration` step (CI ignored
    tests/test_abi_examples.py, the step ran it). No inline copy is left to
    drift: every pytest the workflow runs goes through a step."""
    jobs = [
        job
        for name in ("integration", "sycl")
        for job in _yaml_fast.safe_load(_read(f".github/workflows/{name}.yml"))[
            "jobs"
        ].values()
    ]
    runs = [
        step["run"]
        for job in jobs
        for step in job.get("steps", [])
        if isinstance(step.get("run"), str)
    ]
    assert not [r for r in runs if re.search(r"\bpytest\b", r)], runs
    wired = {
        name
        for r in runs
        for lst in re.findall(r"verify\.py --profile full --only ([\w,-]+)", r)
        for name in lst.split(",")
    } | {
        name
        for job in jobs
        for name in re.findall(
            r"'(integration[\w-]*)'", job.get("env", {}).get("LANE", "")
        )
    }
    assert wired == _INTEGRATION_WORKFLOW_STEPS
    for name in _INTEGRATION_WORKFLOW_STEPS:
        assert verify.FULL in _step(name).profiles, name


def test_integration_linux_leg_is_sharded_without_dropping_a_lane() -> None:
    """The Linux leg outgrew its 40-min budget as one job, so it runs as N
    shards of the integration step. The shards must cover 1..N exactly (a
    missing index drops a slice of the tests, a duplicate runs one twice), the
    step must pass the same N it is matrixed over and balance on the
    integration lane's own weights, and each tool lane that shares the leg
    (libabigail, ABICC, libz demo) must run on exactly one existing shard."""
    workflow = _yaml_fast.safe_load(_read(".github/workflows/integration.yml"))
    job = workflow["jobs"]["integration"]
    matrix = job["strategy"]["matrix"]
    assert set(matrix) == {"os", "shard"} and len(matrix["os"]) == 1
    # The full run's shards, then a pull request's.
    full, sliced = map(json.loads, re.findall(r"'(\[.*?\])'", matrix["shard"]))
    for shards in (full, sliced):
        assert shards == list(range(1, len(shards) + 1)) and len(shards) >= 2
    ordinary = "github.event_name == 'pull_request' && !contains("
    count = workflow["env"]["LINUX_INTEGRATION_SHARDS"]
    night = "github.event.schedule {} '37 2 * * 1-6'"
    assert matrix["shard"].startswith(
        "${{ fromJSON((" + night.format("!=") + " && github.event_name != "
        "'pull_request' || contains("
    )
    assert night.format("==") + " || " in count
    assert ordinary in count
    assert re.findall(r"'(\d+)'", count) == [str(len(sliced)), str(len(full))]
    steps = {st.get("name"): st for st in job["steps"]}
    addopts = steps["Integration tests (Linux, with coverage)"]["env"]["PYTEST_ADDOPTS"]
    assert (
        "--collect-partition=${{ matrix.shard }}/${{ strategy.job-total }}" in addopts
    ), addopts
    weights = re.search(r"--shard-weights=(\S+)", addopts)
    assert weights and (ROOT / weights.group(1)).is_file(), addopts
    for name, lane in (
        ("Measure native CLI integration coverage", "standalone-module-coverage"),
        ("Linux x86-64 C ABI at L2", "c-abi-linux"),
        ("libabigail parity", "libabigail-parity"),
        ("ABICC parity", "abicc-parity"),
        ("End-to-end demo (libz)", "demo-libz"),
    ):
        step = steps[name]
        assert f"--only {lane}" in step["run"]
        shards = [int(m) for m in re.findall(r"matrix\.shard == (\d+)", step["if"])]
        assert len(shards) == 1 and shards[0] in sliced, (name, step["if"])


def test_integration_step_excludes_the_files_other_lanes_own() -> None:
    cmd = _step("integration").cmd
    assert "--ignore=tests/test_abi_examples.py" in cmd
    assert "--ignore=tests/test_cross_platform_integration.py" in cmd
    assert "--ignore=tests/test_abiforge_c_abi_l2.py" in cmd
    assert "tests/test_cross_platform_integration.py" in _step("native-compare").cmd
    assert "tests/test_abiforge_c_abi_l2.py" in _step("c-abi-linux").cmd


def test_integration_and_standalone_lanes_split_the_linux_files() -> None:
    """On Linux each standalone-module file runs in one lane, not both; other
    platforms have no standalone lane, so `integration` keeps them there."""
    owned = {
        arg
        for arg in _step("standalone-module-coverage").cmd
        if arg.startswith("tests/")
    }
    assert len(owned) >= 15
    ignored = {
        arg.removeprefix("--ignore=")
        for arg in _step("integration").cmd
        if arg.startswith("--ignore=")
    }
    if sys.platform.startswith("linux"):
        assert owned <= ignored
    else:
        assert not owned & ignored


def test_the_platform_lane_names_existing_integration_files() -> None:
    files = [
        arg for arg in _step("integration-platform").cmd if arg.startswith("tests/")
    ]
    assert files and len(files) == len(set(files))
    for path in files:
        assert "integration" in _read(path), path


def test_env_defaults_yield_to_the_caller_but_env_does_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Linux leg raises the integration floor to 20 through its own
    environment; a step's fixed `env` must still win over the caller."""
    seen: dict[str, str] = {}

    def fake_run(cmd, *, cwd, env):  # noqa: ANN001
        seen.update(env)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(verify, "run_streaming", fake_run)
    step = verify.Step(
        "probe",
        ("true",),
        frozenset({verify.FULL}),
        env={"FIXED": "step"},
        env_defaults={"FLOOR": "1", "OTHER": "d"},
    )
    monkeypatch.setenv("FLOOR", "20")
    monkeypatch.setenv("FIXED", "caller")
    monkeypatch.delenv("OTHER", raising=False)
    verify.run_step(step)
    assert (seen["FLOOR"], seen["FIXED"], seen["OTHER"]) == ("20", "step", "d")
    assert _step("integration").env_defaults == {"ABICHECK_MIN_EXECUTED": "1"}
    assert "ABICHECK_MIN_EXECUTED" not in _step("integration").env


def test_integration_step_leaves_tool_lane_tests_to_their_lanes() -> None:
    """A test marked both `integration` and a tool-lane marker runs once, in
    its tool's lane: the integration step's marker expression must exclude
    every tool lane the full profile also runs."""
    cmd = _step("integration").cmd
    expr = cmd[cmd.index("-m") + 1]
    for marker, lane in (
        ("libabigail", "libabigail-parity"),
        ("abicc", "abicc-parity"),
        ("msvc", "msvc"),
        ("bazel", "bazel"),
    ):
        assert f"not {marker}" in expr, marker
        lane_cmd = _step(lane).cmd
        assert lane_cmd[lane_cmd.index("-m") + 1] == marker, lane
