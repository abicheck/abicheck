"""The non-canonical-interpreter lanes of ``python-compat.yml`` block, with no
``continue-on-error``: a quarter of the suite off the canonical interpreter on every PR,
all of it weekly.

A smoke-only, ``continue-on-error`` 3.15 leg that skipped ordinary PRs let a
3.15-only ``json``/str-Enum serialization break (~1,265 failing tests) merge
unnoticed. This pins each property whose silent loss would reopen that escape:
which interpreters run the full suite, that every shard exists, that nothing
gates the jobs off a PR or swallows their failure, and that the test selection
matches the canonical 3.14 ``unit-tests`` lane (the oracle is ``ci.yml``, not a
copy of the expression). The oldest supported Python (the ``requires-python``
floor) is smoke-only: it must stay in the ``smoke`` matrix, not ``full-suite``.
"""

from __future__ import annotations

import json
import re
import shlex
import tomllib
from pathlib import Path
from typing import Any

import _yaml_fast
import pytest
from _workflow_files import UNLESS_CLOSED

_ROOT = Path(__file__).resolve().parents[1]
_COMPAT = _yaml_fast.safe_load(
    (_ROOT / ".github/workflows/python-compat.yml").read_text()
)
_CI = _yaml_fast.safe_load((_ROOT / ".github/workflows/ci.yml").read_text())
_FULL_JOBS = ("full-suite", "free-threading")


def _run_text(job: dict[str, Any]) -> str:
    return "\n".join(str(step.get("run", "")) for step in job.get("steps", []))


def _marker_expr(job: dict[str, Any]) -> str:
    found = re.findall(r'-m "([^"]+)"', _run_text(job))
    assert len(found) == 1, found
    return found[0]


def _triggers() -> dict[str, Any]:
    # PyYAML reads the bare key ``on`` as boolean True.
    return _COMPAT.get("on") or _COMPAT[True]


def test_runs_on_every_pull_request() -> None:
    assert "pull_request" in _triggers()


def test_the_newest_interpreter_and_the_floor_run_on_every_pr() -> None:
    for name in ("free-threading", "smoke"):
        assert _COMPAT["jobs"][name]["if"] == UNLESS_CLOSED, name
    # The same interpreter version with the GIL is the weekly lane.
    assert "ci:full" in _COMPAT["jobs"]["full-suite"]["if"]
    assert "schedule" in _triggers()


def test_the_pr_lane_skips_only_shell_and_workflow_tests() -> None:
    run = str(_suite_step(_COMPAT["jobs"]["free-threading"])["run"])
    assert re.findall(r"--ignore-glob='([^']+)'", run) == [
        "tests/test_action_*",
        "tests/test_reusable_workflows*",
        "tests/test_publish_baseline*",
    ]
    assert 'if [ "$FULL" != true ]' in run
    assert "--ignore" not in _run_text(_COMPAT["jobs"]["full-suite"])


def _choices(expression: str) -> tuple[list[Any], list[Any]]:
    """The (full, PR) lists of ``fromJSON(<full?> && '<full>' || '<pr>')``."""
    full, sparse = re.findall(r"'(\[[^']*\])'", expression)
    return json.loads(full), json.loads(sparse)


@pytest.mark.parametrize("name", [*_FULL_JOBS, "smoke"])
def test_no_lane_is_allowed_to_fail(name: str) -> None:
    job = _COMPAT["jobs"][name]
    assert "continue-on-error" not in job, f"{name} must not swallow failures"
    for step in job.get("steps", []):
        assert "continue-on-error" not in step, (name, step.get("name"))


def test_full_suite_runs_the_newest_interpreter_and_not_the_floor() -> None:
    matrix = _COMPAT["jobs"]["full-suite"]["strategy"]["matrix"]
    floor = tomllib.loads((_ROOT / "pyproject.toml").read_text())["project"][
        "requires-python"
    ].removeprefix(">=")
    assert set(matrix["python-version"]) == {"3.15"}
    # The floor is still exercised, as a smoke lane (wheel install + imports).
    full, sparse = _choices(
        _COMPAT["jobs"]["smoke"]["strategy"]["matrix"]["python-version"]
    )
    assert sparse == [floor, "3.15"]
    assert set(sparse) < set(full)


def test_free_threading_job_runs_a_free_threaded_interpreter_on_path() -> None:
    job = _COMPAT["jobs"]["free-threading"]
    (setup,) = [
        step
        for step in job["steps"]
        if step.get("uses", "").startswith("actions/setup-python@")
    ]
    assert setup["with"]["python-version"] == "3.15t"
    assert setup["with"].get("update-environment", True) is True
    assert "sys._is_gil_enabled()" in _run_text(job)
    full_step = next(
        s for s in job["steps"] if "--collect-partition" in str(s.get("run", ""))
    )
    assert full_step.get("env", {}).get("PYTHON_GIL") == "0"


def test_every_shard_runs() -> None:
    full = _COMPAT["jobs"]["full-suite"]
    assert "--collect-partition=${{ matrix.shard }}/3" in _run_text(full)
    assert full["strategy"]["matrix"]["shard"] == [1, 2, 3]

    free = _COMPAT["jobs"]["free-threading"]
    (step,) = [
        s for s in free["steps"] if "--collect-partition" in str(s.get("run", ""))
    ]
    assert '--collect-partition="$PARTITION"' in step["run"]
    assert step["env"]["PARTITION"] == "${{ matrix.shard }}/${{ strategy.job-total }}"
    # A pull request runs an eighth, and eight consecutive PRs run all.
    formula = re.search(r'PARTITION="\$\(\( (.*) \)\)/8"', step["run"])
    assert formula
    parts = [eval(formula[1], {"PR_NUMBER": n}) for n in range(2406, 2414)]  # noqa: S307
    assert sorted(parts) == list(range(1, 9))
    for shards in _choices(free["strategy"]["matrix"]["shard"]):
        assert shards == list(range(1, len(shards) + 1))


@pytest.mark.parametrize("name", _FULL_JOBS)
def test_selection_matches_the_canonical_lane(name: str) -> None:
    assert _marker_expr(_COMPAT["jobs"][name]) == _marker_expr(
        _CI["jobs"]["unit-tests"]
    )


def _suite_step(job: dict[str, Any]) -> dict[str, Any]:
    return next(
        s for s in job["steps"] if "--collect-partition" in str(s.get("run", ""))
    )


def _active_suite_command(run: str) -> list[str]:
    """The shard's pytest invocation as the shell runs it: comment lines
    dropped, ``\\``-continuations joined, split into argv by ``shlex``. An
    option that only appears in a comment, or on a different command, is not
    in it."""
    lines = [ln for ln in run.splitlines() if not ln.lstrip().startswith("#")]
    joined = re.sub(r"\\\n", " ", "\n".join(lines))
    (command,) = [c for c in joined.splitlines() if "pytest tests/" in c]
    return shlex.split(command)


def _minutes(spec: str) -> float:
    m = re.fullmatch(r"(\d+)([smh]?)", spec)
    assert m, spec
    return int(m.group(1)) * {"s": 1 / 60, "": 1 / 60, "m": 1, "h": 60}[m.group(2)]


@pytest.mark.parametrize("name", _FULL_JOBS)
def test_a_hang_is_diagnosed_inside_the_job_budget(name: str) -> None:
    """A hung shard must name its test and keep its log, not run into the job
    timeout silently (the 3.15 hang on #1961 left no log at all).

    Each layer must fire before the next one up: faulthandler's C-level stack
    dump before pytest-timeout's per-test kill, that kill before the shell
    watchdog, and the shell watchdog (plus its SIGKILL grace) before the job's
    own ``timeout-minutes``.
    """
    job = _COMPAT["jobs"][name]
    run = str(_suite_step(job)["run"])
    assert "set -o pipefail" in run  # `| tee` must not mask pytest's status
    per_test = tomllib.loads((_ROOT / "pyproject.toml").read_text())["tool"]["pytest"][
        "ini_options"
    ]["timeout"]
    argv = _active_suite_command(run)
    options = [argv[i + 1] for i, tok in enumerate(argv[:-1]) if tok == "-o"]
    dump = [o for o in options if o.startswith("faulthandler_timeout=")]
    assert len(dump) == 1, argv
    assert 0 < int(dump[0].split("=", 1)[1]) < per_test, argv
    # The signal method cannot interrupt a main thread stuck in C code.
    assert "timeout_method=thread" in options, argv
    # The watchdog wraps the pytest command itself, not a sibling command.
    assert argv[:2] == ["timeout", "--signal=ABRT"], argv
    watchdog = re.search(
        r"timeout --signal=ABRT --kill-after=(\d+[smh]?) (\d+[smh]?) ", run
    )
    assert watchdog, run
    kill_after, limit = (_minutes(g) for g in watchdog.groups())
    assert per_test / 60 < limit
    assert limit + kill_after < job["timeout-minutes"] - 2  # setup + upload
    assert re.search(r'--junitxml="\$RUNNER_TEMP/[^"]+"', run)
    assert re.search(r'\| tee "\$RUNNER_TEMP/[^"]+"', run)

    steps = job["steps"]
    upload = next(
        s
        for s in steps
        if str(s.get("uses", "")).startswith("actions/upload-artifact@")
    )
    assert steps.index(upload) > steps.index(_suite_step(job))
    assert upload.get("if") == "always()"  # also on failure and cancellation
    paths = upload["with"]["path"]
    assert "pytest.log" in paths and "pytest-junit.xml" in paths
