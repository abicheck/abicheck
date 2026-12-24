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
    """The canary has no standalone-module step, so nothing may be left to one."""
    import _yaml_fast
    import verify_module_lane

    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.delenv("ABICHECK_INTEGRATION_ALONE", raising=False)
    assert verify_module_lane.standalone_module_ignores()
    monkeypatch.setenv("ABICHECK_INTEGRATION_ALONE", "1")
    assert verify_module_lane.standalone_module_ignores() == ()
    jobs = _yaml_fast.safe_load(
        (REPO_ROOT / ".github/workflows/toolchain-canary.yml").read_text("utf-8")
    )["jobs"]
    steps = [step for job in jobs.values() for step in job.get("steps", ())]
    alone = [s for s in steps if "--only integration " in str(s.get("run", ""))]
    assert alone and all(s["env"]["ABICHECK_INTEGRATION_ALONE"] == "1" for s in alone)
