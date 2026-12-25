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

"""A pull request takes one PR-vs-base measurement, ``main`` all of them daily."""

from __future__ import annotations

import subprocess
import sys

import _yaml_fast
import pytest

from scripts import classify_perf_paths as classify
from tests._workflow_files import REPO_ROOT, read_repo_text

NAMES = {"regression", "l2-cli", "header-graph"}
WORKFLOW = _yaml_fast.safe_load(
    read_repo_text(REPO_ROOT / ".github/workflows/performance.yml")
)
JOBS = WORKFLOW["jobs"]


def _outputs(changed: str, *args: str) -> dict[str, str]:
    run = subprocess.run(
        [sys.executable, "scripts/classify_perf_paths.py", *args],
        input=changed,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
        env={"PATH": ""},
    )
    return dict(line.split("=", 1) for line in run.stdout.splitlines())


@pytest.mark.parametrize("first", [0, 2430, 2431])
def test_consecutive_pull_requests_take_every_measurement(first: int) -> None:
    turns = [
        classify.measurements(["abicheck/checker.py"], first + n) for n in range(3)
    ]
    assert [len(turn) for turn in turns] == [1, 1, 1]
    assert set(sum(turns, [])) == NAMES == set(classify.MEASUREMENTS)


@pytest.mark.parametrize("name", sorted(NAMES))
def test_a_changed_harness_is_run(name: str) -> None:
    for pattern in classify.MEASUREMENTS[name]:
        paths = [p.relative_to(REPO_ROOT).as_posix() for p in REPO_ROOT.glob(pattern)]
        assert paths, pattern
        for path in paths:
            assert classify.changed_files_are_perf_sensitive([path]), path
            for number in range(3):
                assert name in classify.measurements([path], number), path


@pytest.mark.parametrize(
    ("changed", "args", "expected"),
    [
        ("abicheck/checker.py", ["--pr-number", "3"], {"regression"}),
        ("README.md", ["--pr-number", "3"], set()),
        ("scripts/perf_baseline.py", ["--pr-number", "3"], NAMES),
        (".github/workflows/performance.yml", ["--pr-number", "3"], NAMES),
        # The daily comparison of `main`, then the weekly and manual runs.
        ("abicheck/checker.py", [], NAMES),
        ("", [], set()),
        ("", ["--always"], NAMES),
    ],
)
def test_the_command(changed: str, args: list[str], expected: set[str]) -> None:
    out = _outputs(changed, *args)
    assert set(out["measure"].split()) == expected
    assert out["run"] == ("true" if expected else "false")


@pytest.mark.parametrize(
    ("label", "changed", "expected"),
    [
        ("performance", "README.md", NAMES),
        ("ci:full", "abicheck/checker.py", NAMES),
        ("ci:full", "README.md", set()),
        ("other", "abicheck/checker.py", {"regression"}),
    ],
)
def test_labels(label: str, changed: str, expected: set[str]) -> None:
    out = _outputs(
        changed,
        *("--pr-number", "3", "--force-label", "performance"),
        *("--current-labels", f"docs,{label}"),
    )
    assert set(out["measure"].split()) == expected


def test_each_measurement_asks_for_its_own_turn() -> None:
    harness = {
        "benchmark_scaling.py": "regression",
        "check_l2_cli_perf.py": "l2-cli",
        "check_l2_scaling_perf.py": "l2-cli",
        "check_header_graph_perf.py": "header-graph",
    }
    seen = set()
    for job in ("regression", "l2-cli-perf"):
        for step in JOBS[job]["steps"]:
            for script, name in harness.items():
                if f"head/scripts/{script}" in str(step.get("run")) or (
                    f"python scripts/{script}" in str(step.get("run"))
                ):
                    condition = str(step.get("if", "")) + JOBS[job]["if"] * (
                        job == "regression"
                    )
                    weekly = condition == "needs.classify.outputs.base == ''"
                    assert weekly or f"outputs.measure, '{name}')" in condition, step
                    seen.add(name)
    assert seen == NAMES


def test_main_is_compared_with_its_previous_day() -> None:
    # YAML 1.1 reads the key ``on`` as a boolean.
    triggers = WORKFLOW.get("on", WORKFLOW.get(True))
    crons = {entry["cron"] for entry in triggers["schedule"]}
    [daily] = [cron for cron in crons if cron.endswith("* * *")]
    [weekly] = crons - {daily}
    script = JOBS["classify"]["steps"][-1]["run"]
    assert f'"$CRON" = "{daily}"' in script and "--before=25.hours" in script
    # The sweeps that compare nothing stay weekly.
    assert f"github.event.schedule == '{weekly}'" in JOBS["l2-cli-extended"]["if"]
    for job in ("scaling", "header-graph-perf"):
        assert "needs.classify.outputs.base == ''" in JOBS[job]["if"]
    # And no measurement still reads the base of a pull request that is not there.
    for job in ("regression", "l2-cli-perf"):
        assert "pull_request.base.sha" not in str(JOBS[job])
