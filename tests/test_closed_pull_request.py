# SPDX-License-Identifier: Apache-2.0
"""Closing or merging a pull request ends its CI run.

A run that nobody will read used to continue after the merge: 160
runner-minutes per pull request over 40 of them. The ``closed`` event starts
each workflow once more, its concurrency group cancels the unfinished run, and
every job of the new run is skipped, so the cancellation needs no runner.
"""

from __future__ import annotations

import re
from typing import Any

import _yaml_fast
import pytest
from _gha_expressions import render
from _workflow_files import UNLESS_CLOSED, read_repo_text, workflow_paths

# A run of these costs a minute or two, needs a label that few pull requests
# have, or has a job that must clean up after a run that was cut short.
LEFT_TO_FINISH = {
    "agentready",
    "bugfix-test-contract",
    "changelog-check",
    "clang-plugin",
    "cli-interface-check",
    "dependency-review",
    "docs-review-triggers",
    "eval-suite",
    "gitleaks",
    "real-library-corpus",
    "reference-mode",
    "test-baseline-rotation",
}
_NO_PULL_REQUEST = re.compile(
    r"github\.event_name (!= 'pull_request'|== '(schedule|workflow_dispatch)')"
    r"|github\.event\.schedule == '[^']+'"
    # `resolve` reports `run`; skipped, it reports nothing.
    r"|needs\.resolve\.outputs\.run == 'true'"
)


def _pull_request_workflows() -> dict[str, dict[str, Any]]:
    found = {}
    for path in workflow_paths():
        document = _yaml_fast.safe_load(read_repo_text(path))
        triggers = document.get("on", document.get(True))
        if not isinstance(triggers, dict):  # `on: pull_request` or a list
            triggers = dict.fromkeys(
                [triggers] if isinstance(triggers, str) else triggers
            )
        if "pull_request" in triggers:
            found[path.stem] = {**document, "on": triggers}
    return found


WORKFLOWS = _pull_request_workflows()


def _split(expression: str, operator: str) -> list[str]:
    """The operands of *operator* outside every parenthesis."""
    parts, depth, start = [], 0, 0
    for n, char in enumerate(expression):
        depth += (char == "(") - (char == ")")
        if depth == 0 and expression.startswith(operator, n):
            parts.append(expression[start:n].strip())
            start = n + len(operator)
    return [*parts, expression[start:].strip()]


def _runs_when_closed(expression: str) -> bool:
    """Whether some alternative of a job's ``if`` is not ruled out."""
    text = expression.strip().removeprefix("${{").removesuffix("}}").strip()
    if text.startswith("(") and len(_split(text, "&&")) == 1 and text.endswith(")"):
        if len(_split(text, "||")) == 1:
            return _runs_when_closed(text[1:-1])
    alternatives = _split(text, "||")
    if len(alternatives) > 1:
        return any(map(_runs_when_closed, alternatives))
    return not any(
        term == UNLESS_CLOSED
        or _NO_PULL_REQUEST.fullmatch(term)
        or (term.startswith("(") and not _runs_when_closed(term))
        for term in _split(text, "&&")
    )


def _started(jobs: dict[str, Any]) -> list[str]:
    """The jobs that a ``closed`` event would run."""
    started = []
    for name, job in jobs.items():
        condition = str(job.get("if", ""))
        # Without a status function, a job is skipped with what it needs.
        follows = job.get("needs") and not re.search(
            r"(always|cancelled|failure)\(\)", condition
        )
        if not follows and _runs_when_closed(condition):
            started.append(name)
    return started


@pytest.mark.parametrize("name", sorted(WORKFLOWS))
def test_closing_a_pull_request_ends_its_run(name: str) -> None:
    workflow = WORKFLOWS[name]
    types = (workflow["on"]["pull_request"] or {}).get("types", [])
    if name in LEFT_TO_FINISH:
        assert "closed" not in types
        return
    # Naming a type replaces GitHub's default three.
    assert {"opened", "synchronize", "reopened", "closed"} <= set(types)
    assert _started(workflow["jobs"]) == []

    group = workflow["concurrency"]["group"]
    running = {
        "github.workflow": "W",
        "github.event_name": "pull_request",
        "github.event.action": "synchronize",
        "github.event.pull_request.number": "7",
        "github.ref": "refs/pull/7/merge",
        "github.run_id": "1",
    }
    closing = {
        **running,
        "github.event.action": "closed",
        "github.run_id": "2",
        "github.ref": "refs/heads/main",
    }
    assert "7" in render(group, running)
    assert render(group, running) == render(group, closing)
    assert workflow["concurrency"]["cancel-in-progress"] in (
        True,
        "${{ github.event_name == 'pull_request' }}",
    )


@pytest.mark.parametrize(
    ("condition", "runs"),
    [
        ("", True),
        (UNLESS_CLOSED, False),
        ("${{ !cancelled() }}", True),
        (f"${{{{ {UNLESS_CLOSED} && !cancelled() }}}}", False),
        (f"{UNLESS_CLOSED} && a == 'b' || c == 'd'", True),
        (f"{UNLESS_CLOSED} && (a == 'b' || c == 'd')", False),
        ("github.event_name == 'schedule'", False),
        ("!cancelled() && needs.resolve.outputs.run == 'true'", False),
        ("!cancelled() || needs.resolve.outputs.run == 'true'", True),
        ("github.event_name == 'schedule' || contains(x, 'ci:full')", True),
        ("(github.event_name == 'schedule' && x) || a == 'b'", True),
        ("github.event.schedule != '37 2 * * 1-6'", True),
    ],
)
def test_the_reading_of_a_condition(condition: str, runs: bool) -> None:
    assert _runs_when_closed(condition) is runs


def test_a_job_that_outlives_a_skipped_one_is_seen() -> None:
    jobs = {
        "plan": {"if": UNLESS_CLOSED},
        "after": {"needs": "plan"},
        "anyway": {"needs": "plan", "if": "${{ !cancelled() }}"},
    }
    assert _started(jobs) == ["anyway"]
