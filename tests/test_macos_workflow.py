# Copyright 2026 Nikolay Petrov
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
"""A pull request starts macOS runners only for a change that can affect them."""

from __future__ import annotations

import subprocess

import _yaml_fast
import pytest
import verify
import verify_module_lane
from _workflow_files import REPO_ROOT, UNLESS_CLOSED, read_repo_text, workflow_paths
from test_workflow_path_filter_closure import _covers

MACOS = _yaml_fast.safe_load(read_repo_text(REPO_ROOT / ".github/workflows/macos.yml"))
# YAML 1.1 reads the key ``on`` as a boolean.
TRIGGERS = MACOS.get("on", MACOS.get(True))
PATHS = TRIGGERS["pull_request"]["paths"]


def _tracked(pattern: str) -> list[str]:
    return subprocess.run(
        ["git", "ls-files", pattern],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()


def test_every_test_and_mach_o_module_the_jobs_run_starts_them() -> None:
    native = next(step for step in verify.STEPS if step.name == "native-compare")
    tests = [part for part in native.cmd if part.startswith("tests/")]
    assert tests
    mach_o = [p for p in _tracked("abicheck") if "macho" in p or "mach_o" in p]
    assert len(mach_o) > 5
    for path in (*verify_module_lane.PLATFORM_INTEGRATION_FILES, *tests, *mach_o):
        assert _covers(PATHS, path), path


@pytest.mark.parametrize("path", PATHS)
def test_each_path_matches_a_file(path: str) -> None:
    assert any(_covers([path], file) for file in _tracked("."))


@pytest.mark.parametrize(
    "path",
    [
        "abicheck/policy/finding_disposition/pipeline.py",
        "abicheck/extract/headers/castxml/functions.py",
        "abiforge/operators/elf.py",
        "tests/test_labels.py",
        "docs/index.md",
    ],
)
def test_an_ordinary_change_starts_no_macos_runner(path: str) -> None:
    assert not _covers(PATHS, path)


def test_no_other_workflow_starts_macos_on_an_ordinary_pull_request() -> None:
    for file in workflow_paths():
        doc = _yaml_fast.safe_load(read_repo_text(file))
        triggers = doc.get("on", doc.get(True))
        if file.name == "macos.yml" or "pull_request" not in (triggers or {}):
            continue
        for name, job in doc["jobs"].items():
            runs_macos = "macos" in str(job.get("runs-on")) + str(job.get("strategy"))
            gate = str(job.get("if", ""))
            assert not runs_macos or "ci:full" in gate, f"{file.name}: {name}"


def test_the_whole_lane_still_runs_nightly_and_the_action_weekly() -> None:
    crons = {entry["cron"] for entry in TRIGGERS["schedule"]}
    assert crons == {"37 2 * * 1-6", "37 2 * * 0"}
    jobs = MACOS["jobs"]
    assert jobs["integration"]["if"] == UNLESS_CLOSED
    assert (
        jobs["action"]["if"]
        == f"{UNLESS_CLOSED} && github.event.schedule != '37 2 * * 1-6'"
    )
    assert jobs["action"]["strategy"]["matrix"]["dependency-source"] == [
        "conda-forge",
        "conda-forge-clang20",
    ]
