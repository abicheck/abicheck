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
"""The sparse selections of the formal and catalog lanes lose no operator or case."""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from _validate_examples_cli import parse_slice
from _workflow_exec import bash_executable, require_bash
from _workflow_files import read_repo_text

from formal.tla.trace_corpus import sparse

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("total", [1, 2, 3, 7])
def test_catalog_slices_partition_the_cases(total: int) -> None:
    names = [f"case{n}" for n in range(23)]
    parts = [names[parse_slice(f"{k}/{total}")] for k in range(1, total + 1)]
    assert sorted(sum(parts, [])) == sorted(names)
    assert max(map(len, parts)) - min(map(len, parts)) <= 1


@pytest.mark.parametrize("spec", ["", "1", "0/2", "3/2", "a/b", "1/2/3"])
def test_a_bad_catalog_slice_is_rejected(spec: str) -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        parse_slice(spec)


def test_sparse_traces_keep_every_operator_and_seed() -> None:
    cells = [
        (SimpleNamespace(name=f"op{o}"), SimpleNamespace(name=f"seed{s}"))
        for o in range(9)
        for s in range(3)
        if o or s == 2
    ]
    chosen = sparse(cells)
    assert [op.name for op, _ in chosen] == [f"op{o}" for o in range(9)]
    assert {seed.name for _, seed in chosen} == {"seed0", "seed1", "seed2"}
    assert all(cell in cells for cell in chosen)


@pytest.mark.parametrize(
    "codes", [(0,), (0, 0, 0, 0, 0), (3,), (0, 3, 0), (3, 0, 0, 0, 0), (1, 2, 3)]
)
def test_parallel_witnesses_report_every_failure(
    tmp_path: Path, codes: tuple[int, ...]
) -> None:
    require_bash()
    script = [
        "set -euo pipefail",
        # Two slots, whatever this machine has.
        "nproc() { echo 2; }",
        '. "$1/formal/experiments/parallel_witnesses.sh"',
        *(
            f"python -c 'import sys; print({n}); sys.exit({code})' > \"$2/{n}\""
            for n, code in enumerate(codes)
        ),
        "finish_witnesses",
        "echo done",
    ]
    run = subprocess.run(
        [
            bash_executable(),
            "-c",
            "\n".join(script),
            "-",
            str(REPO_ROOT),
            str(tmp_path),
        ],
        text=True,
        capture_output=True,
    )
    assert [(tmp_path / str(n)).read_text().strip() for n in range(len(codes))] == [
        str(n) for n in range(len(codes))
    ]
    failed = sum(code != 0 for code in codes)
    assert (run.returncode == 0) == (failed == 0), run.stderr
    assert ("done" in run.stdout) == (failed == 0)
    assert run.stdout.count("sys.exit(") == failed


def test_every_step_that_starts_parallel_witnesses_waits_for_them() -> None:
    import _yaml_fast

    text = read_repo_text(REPO_ROOT / ".github/workflows/formal-lean.yml")
    steps = [
        step["run"]
        for job in _yaml_fast.safe_load(text)["jobs"].values()
        for step in job["steps"]
        if "parallel_witnesses.sh" in step.get("run", "")
    ]
    assert steps
    for run in steps:
        assert run.rstrip().splitlines()[-1].strip() == "finish_witnesses"
        assert "| tee" not in run


def test_a_change_to_the_language_witnesses_starts_their_clang_replays() -> None:
    """formal-lean.yml leaves the Clang replays to integration tests on a PR."""
    import _yaml_fast
    from test_workflow_path_filter_closure import _covers

    def paths(workflow: str) -> list[str]:
        doc = _yaml_fast.safe_load(
            read_repo_text(REPO_ROOT / ".github/workflows" / workflow)
        )
        return doc.get("on", doc.get(True))["pull_request"]["paths"]

    witnesses = set(
        re.findall(
            r"python -m ((?:abiforge\.run|formal\.experiments)\.\w+)",
            read_repo_text(REPO_ROOT / ".github/workflows/formal-lean.yml"),
        )
    )
    assert len(witnesses) > 50
    for module in witnesses:
        file = module.replace(".", "/") + ".py"
        assert (REPO_ROOT / file).is_file()
        assert _covers(paths("integration.yml"), file), file
        assert _covers(paths("formal-lean.yml"), file), file


def test_tla_jobs_run_when_what_they_check_changes() -> None:
    import _yaml_fast

    doc = _yaml_fast.safe_load(
        read_repo_text(REPO_ROOT / ".github/workflows/formal-tla.yml")
    )
    # YAML 1.1 reads the key ``on`` as a boolean.
    triggers = doc.get("on", doc.get(True))
    assert set(doc["jobs"]) == {"tlc", "trace-validation"}
    assert triggers["schedule"] and "workflow_dispatch" in triggers
    paths = triggers["pull_request"]["paths"]
    for path in paths:
        assert list(REPO_ROOT.glob(path)), f"{path} matches nothing"

    def covered(module: str) -> bool:
        file = module.replace(".", "/") + ".py"
        return any(fnmatch.fnmatch(file, path.replace("**", "*")) for path in paths)

    # The modules the job's own scripts import from the formal tree.
    text = read_repo_text(REPO_ROOT / "formal/tla/check_language_scenarios.py")
    modules = re.findall(r"^from (formal\.\S+) import", text, re.M)
    assert modules and all(map(covered, modules))
    assert covered("abicheck.policy.finding_disposition.pipeline")
    assert not covered("abiforge.operators.elf")


def test_the_canary_runs_what_the_integration_step_leaves_out(monkeypatch) -> None:
    """Both halves of the lane run there, the second with Clang 19: its tests
    read template arguments that Clang 18 does not print in full."""
    import _yaml_fast
    import verify_module_lane

    monkeypatch.setattr("sys.platform", "linux")
    assert verify_module_lane.standalone_module_ignores()
    jobs = _yaml_fast.safe_load(
        read_repo_text(REPO_ROOT / ".github/workflows/toolchain-canary.yml")
    )["jobs"]
    steps = [step for job in jobs.values() for step in job.get("steps", ())]

    def running(step: str) -> list[dict]:
        return [s for s in steps if f"--only {step} " in str(s.get("run", ""))]

    [whole], [modules] = running("integration"), running("standalone-module-coverage")
    assert modules["env"]["PYTEST_ADDOPTS"] == whole["env"]["PYTEST_ADDOPTS"]
    assert "llvm-19/bin" in modules["run"] and "llvm-19" not in whole["run"]
    # The canary has no SPIR-V tools; without the switch the step never starts.
    monkeypatch.delenv("ABICHECK_MODULE_TOOLS_OPTIONAL", raising=False)
    assert "spirv-as" in verify_module_lane.standalone_module_tools()
    monkeypatch.setenv(
        "ABICHECK_MODULE_TOOLS_OPTIONAL",
        modules["env"]["ABICHECK_MODULE_TOOLS_OPTIONAL"],
    )
    assert verify_module_lane.standalone_module_tools() == ("clang++", "g++")


def test_every_pull_request_lane_of_thinned_tests_is_sparse() -> None:
    """A lane that leaves the variable unset silently runs the full matrix."""
    import _yaml_fast
    import verify
    from _workflow_files import workflow_paths

    thinned = {
        step.name
        for step in verify.STEPS
        if verify._is_pytest_step(step)
        and not all(x in " ".join(step.cmd) for x in ("not integration", "not slow"))
        and "repo_scan" not in step.cmd
        # The full campaigns: a pull request runs those whose test it changes.
        and step.name != "abiforge-matrices"
    }
    assert {"integration", "clang-sensitive", "sycl", "slow"} <= thinned
    lanes = {}
    for path in workflow_paths():
        text = read_repo_text(path)
        doc = _yaml_fast.safe_load(text)
        if "pull_request" not in (doc.get("on", doc.get(True)) or {}):
            continue
        named = {
            name
            for group in re.findall(r"--only[ =]([\w,-]+)", text)
            for name in group.split(",")
        }
        if named & thinned:
            lanes[path.name] = "ABICHECK_TEST_MATRIX:" in text
    assert {"integration.yml", "clang-latest.yml", "sycl.yml", "macos.yml"} <= set(
        lanes
    )
    assert all(lanes.values()), lanes


def test_no_matrix_include_brings_back_a_cell_the_pull_request_leaves_out() -> None:
    """GitHub adds an ``include`` entry that matches no combination as a new one."""
    import _yaml_fast
    from _workflow_files import workflow_paths

    seen = 0
    for path in workflow_paths():
        for name, job in _yaml_fast.safe_load(read_repo_text(path))["jobs"].items():
            matrix = (job.get("strategy") or {}).get("matrix")
            if not isinstance(matrix, dict):
                continue
            for axis, values in matrix.items():
                if axis == "include" or "ci:full" not in str(values):
                    continue
                seen += 1
                reduced = re.search(r"\|\| '(\[.*?\])'", values)
                assert reduced, f"{path.name}: {name}"
                kept = json.loads(reduced[1])
                for entry in matrix.get("include", ()):
                    assert entry.get(axis, kept[0]) in kept, f"{path.name}: {name}"
    assert seen >= 4
