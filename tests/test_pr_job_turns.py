# SPDX-License-Identifier: Apache-2.0
"""Every campaign job runs in its turn, and whenever its own files change."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest
from _workflow_files import REPO_ROOT, read_repo_text

from tests import pr_job_turns

WORKFLOWS = {
    "formal-lean.yml": {
        "lean-and-tla",
        "language-scenarios",
        "cxx26-witnesses",
        "linux-l2-checklist",
        "linux-coverage-map",
    },
    "compatibility-assurance.yml": {
        "measured-claims",
        "generated-edits",
        "analysis-equivalence",
    },
}


def _text(name: str) -> str:
    return read_repo_text(REPO_ROOT / ".github/workflows" / name)


def _document(name: str) -> dict:
    import _yaml_fast

    return _yaml_fast.safe_load(_text(name))


@pytest.mark.parametrize("name", WORKFLOWS)
def test_consecutive_pull_requests_take_every_job(name: str) -> None:
    jobs = WORKFLOWS[name]
    assert set(pr_job_turns.jobs_with_turns(_text(name))) == jobs
    turns = [
        pr_job_turns.chosen(name, _text(name), 2430 + n, ["abicheck/checker.py"])
        for n in range(len(jobs))
    ]
    assert sorted(sum(turns, [])) == sorted(jobs)


@pytest.mark.parametrize("name", WORKFLOWS)
def test_a_change_to_what_a_job_runs_starts_it(name: str) -> None:
    for job, own in pr_job_turns.jobs_with_turns(_text(name)).items():
        assert own, job
        for path in own:
            assert (REPO_ROOT / path).is_file(), path
            for number in range(len(WORKFLOWS[name])):
                assert job in pr_job_turns.chosen(name, _text(name), number, [path])


@pytest.mark.parametrize("name", WORKFLOWS)
@pytest.mark.parametrize(
    "path", ["", "formal/lean/A.lean", "pyproject.toml", ".github/workflows/{}"]
)
def test_a_shared_or_unknown_change_starts_every_job(name: str, path: str) -> None:
    changed = [path.format(name), "README.md"] if path else []
    assert set(pr_job_turns.chosen(name, _text(name), 1, changed)) == WORKFLOWS[name]


@pytest.mark.parametrize("name", WORKFLOWS)
def test_the_jobs_ask_the_plan_for_themselves(name: str) -> None:
    doc = _document(name)
    # YAML 1.1 reads the key ``on`` as a boolean.
    assert doc.get("on", doc.get(True))["schedule"]
    assert doc["concurrency"]["cancel-in-progress"] is True
    for job, body in doc["jobs"].items():
        if job == "plan":
            assert "'ci:full'" in body["if"]
        elif job in WORKFLOWS[name]:
            assert body["needs"] == "plan"
            assert f"fromJSON(needs.plan.outputs.jobs), '{job}')" in body["if"]
            assert "needs.plan.result == 'skipped'" in body["if"]
        else:
            # The rest never runs on an ordinary pull request.
            assert "pull_request" in body["if"] or "schedule" in body["if"]


def test_the_command_prints_a_job_output() -> None:
    run = subprocess.run(
        [sys.executable, "tests/pr_job_turns.py", "formal-lean.yml", "7"],
        input="abiforge/model/space.py\n",
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    key, _, value = run.stdout.strip().partition("=")
    assert key == "jobs" and json.loads(value) == ["cxx26-witnesses"]
