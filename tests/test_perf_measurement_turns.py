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

import ast
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import _yaml_fast
import pytest
from _workflow_exec import find_run_step, have_bash, make_workspace, run_step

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


def _scripts_behind(path: Path, seen: set[Path]) -> set[Path]:
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
        else:
            continue
        for name in names:
            found = path.with_name(name.removeprefix("scripts.") + ".py")
            if found.is_file() and found not in seen:
                seen.add(found)
                _scripts_behind(found, seen)
    return seen


@pytest.mark.parametrize("name", sorted(NAMES))
def test_a_changed_import_of_a_harness_runs_it(name: str) -> None:
    for pattern in classify.MEASUREMENTS[name]:
        for harness in REPO_ROOT.glob(pattern):
            for path in _scripts_behind(harness, set()):
                changed = ["abicheck/checker.py", f"scripts/{path.name}"]
                for number in range(3):
                    assert name in classify.measurements(changed, number), changed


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
        ("ci:full", "README.md", NAMES),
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
    assert f'"$CRON" = "{daily}"' in script
    assert f"github.event.schedule == '{daily}'" in WORKFLOW["run-name"]
    # The sweeps that compare nothing stay weekly.
    assert f"github.event.schedule == '{weekly}'" in JOBS["l2-cli-extended"]["if"]
    for job in ("scaling", "header-graph-perf"):
        assert "needs.classify.outputs.base == ''" in JOBS[job]["if"]
    # And no measurement still reads the base of a pull request that is not there.
    for job in ("regression", "l2-cli-perf"):
        assert "pull_request.base.sha" not in str(JOBS[job])


TITLE = "Performance, daily comparison"
MADE = "Daily run: every comparison was made"
#: How that step of the two jobs ended in a failed run, by run.
FAILED_RUNS = {9: ["success", "success"], 7: [], 5: ["success", "failure"]}
REPORTS = {
    "regression": ["head.json", "head-memory.json"],
    "l2-cli-perf": [
        "reports/perf/l2_cli_gated.json",
        "base_header_graph.json",
        "reports/perf/header_graph.json",
    ],
}


@pytest.mark.skipif(not have_bash(), reason="needs bash")
@pytest.mark.parametrize("job", REPORTS)
def test_a_missing_report_fails_the_daily_run(tmp_path: Path, job: str) -> None:
    step = find_run_step("performance.yml", job, MADE)
    assert JOBS[job]["steps"][-1]["name"] == MADE
    assert f'"{MADE}"' in JOBS["classify"]["steps"][-1]["run"]
    body = "".join(str(s.get("run", "")) for s in JOBS[job]["steps"][:-1])
    for missing in [None, *REPORTS[job]]:
        name = str(missing).replace("/", "_")
        files = {path: "{}" for path in REPORTS[job] if path != missing}
        workspace = make_workspace(tmp_path / name, files=files)
        result = run_step(step, workspace=workspace, env={})
        assert (result.returncode == 0) == (missing is None), result.stdout
        assert missing is None or f"--json-out {missing}" in body


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


@pytest.mark.skipif(
    not have_bash() or not shutil.which("jq") or os.name == "nt",
    reason="needs bash, jq and an executable stub",
)
@pytest.mark.parametrize(
    ("runs", "base"),
    [
        # The commit of the last daily run, however old, not of the weekly one.
        ([(9, "Performance", "success", 2), (8, TITLE, "success", 0)], 0),
        # A slowdown it reported is not reported every day after.
        ([(9, TITLE, "failure", 1), (8, TITLE, "success", 0)], 1),
        # A run that broke before a comparison leaves its commits to the next.
        ([(7, TITLE, "failure", 1), (6, TITLE, "success", 0)], 0),
        ([(5, TITLE, "failure", 1), (4, TITLE, "success", 0)], 0),
        # A cancelled run compared nothing, and a re-run ignores later ones.
        ([(9, TITLE, "cancelled", 1), (8, TITLE, "success", 0)], 0),
        ([(11, TITLE, "success", 2), (8, TITLE, "success", 0)], 0),
    ],
)
def test_the_daily_base_is_the_previous_daily_run(
    tmp_path: Path, runs: list[tuple[int, str, str, int]], base: int
) -> None:
    workspace = make_workspace(
        tmp_path,
        files={
            "scripts/classify_perf_paths.py": read_repo_text(
                REPO_ROOT / "scripts/classify_perf_paths.py"
            )
        },
    )
    _git(workspace, "init", "-q")
    shas = []
    for number in range(3):
        target = workspace / "abicheck/checker.py"
        target.parent.mkdir(exist_ok=True)
        target.write_text(f"X = {number}\n", encoding="utf-8")
        _git(workspace, "add", ".")
        _git(workspace, "commit", "-qm", str(number))
        shas.append(_git(workspace, "rev-parse", "HEAD"))
    answer = {
        "workflow_runs": [
            {"id": i, "display_title": t, "conclusion": c, "head_sha": shas[n]}
            for i, t, c, n in runs
        ]
    }
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "runs.json").write_text(json.dumps(answer), encoding="utf-8")
    stub = stubs / "gh"
    stub.write_text(
        f"""#!/bin/sh
case "$2" in
  */jobs*) id=${{2%/jobs*}}; cat "{stubs}/${{id##*/}}.json" ;;
  *) cat "{stubs}/runs.json" ;;
esac
""",
        encoding="utf-8",
    )
    for number, ends in FAILED_RUNS.items():
        jobs = [{"steps": [{"name": MADE, "conclusion": end}]} for end in ends]
        (stubs / f"{number}.json").write_text(
            json.dumps({"jobs": [{"steps": []}, *jobs]}), encoding="utf-8"
        )
    stub.chmod(0o755)
    result = run_step(
        find_run_step(
            "performance.yml", "classify", "Determine changed files and classify"
        ),
        workspace=workspace,
        env={
            "PATH": os.pathsep.join(
                [str(stubs), str(Path(sys.executable).parent), os.environ["PATH"]]
            ),
            "EVENT_NAME": "schedule",
            "CRON": "12 5 * * *",
            "GITHUB_REPOSITORY": "o/r",
            "GITHUB_RUN_ID": "10",
        },
    )
    assert result.returncode == 0, result.stderr
    out = dict(
        line.split("=", 1)
        for line in (workspace / "_github_output")
        .read_text(encoding="utf-8")
        .splitlines()
    )
    assert out["base"] == shas[base]
    assert set(out["measure"].split()) == NAMES
