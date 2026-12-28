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

"""Every coverage report a lane writes must have something that reads it.

Bug class `ci.instrumentation_without_a_consumer`. Coverage instrumentation
costs roughly 60% wall time on the lane carrying it, so a report nobody
uploads, archives or gates is pure loss — and it reads as diligence, which
is why it survives review.

PR #1240 fixed the two sites it found by inspection (the macOS *unit* lane
and the `slow` lane) and registered the class with an explicit known gap:
"nothing asserts the consumer half, so a future lane can reintroduce an
unread report and only a human reading the diff would notice." This module
closes that gap — and closing it immediately found a third site the
inspection had missed, in the *integration* lane, where the producer runs on
`runner.os != 'Windows'` (Linux **and** macOS) while the Codecov upload is
gated to `ubuntu-24.04`. That is the whole argument for making a rule
executable rather than writing it down.

The check is per *matrix combination*, not per file, because that is where
the defect lives: a report can have a perfectly real consumer and still be
orphaned on one platform of the same job. Each job's matrix is expanded, and
both the producing step's and the consuming step's `if:` are evaluated
against that combination through the shared `_gha_expressions` evaluator.
"""

from __future__ import annotations

import itertools
import json
import re
from typing import Any

import _yaml_fast
import pytest
import yaml
from _gha_expressions import condition_holds, runner_os_for
from _workflow_files import WORKFLOW_DIR, read_repo_text, workflow_paths

pytestmark = pytest.mark.repo_scan

#: `--cov-report=xml` writes `coverage.xml`; `--cov-report=xml:NAME` writes NAME.
_COV_REPORT = re.compile(r"--cov-report=xml(?::([\w.\-]+))?")
#: `--cov-report=` with an empty value: no report at all, only the raw
#: `.coverage` data file (the sharded canonical lane, combined elsewhere).
#: Its consumer must name that data file.
_COV_DATA_ONLY = re.compile(r"--cov-report=(?=\s|$)")


def _reports_written(run: str) -> list[str]:
    """Every coverage artifact one `run:` body writes."""
    reports = [match or "coverage.xml" for match in _COV_REPORT.findall(run)]
    reports.extend(".coverage" for _ in _COV_DATA_ONLY.finditer(run))
    return reports


def _matrix_combinations(job: dict[str, Any]) -> list[dict[str, Any]]:
    """Expand a job's matrix the way GitHub does.

    The cross product of the list-valued axes, then `exclude` applied as
    *partial* match, then `include` — which is not simply "append". GitHub
    merges an include entry into every existing combination it is compatible
    with (it adds keys, or restates values already there) and appends it as a
    new combination only when it would *overwrite* an original axis value.
    Appending unconditionally, as this did, produced a standalone
    `{'coverage': True}` leg for an include that should have merged, and
    ignored `exclude` entirely (CodeRabbit review).

    Neither shape exists in this repository today: `ci.yml`'s includes all
    set `os` to a value outside the base axis, which GitHub does append, and
    no workflow uses `exclude` — so the old code was accidentally right for
    the current tree and would have gone wrong on the first compatible
    include anyone added. A job with no matrix has one nameless combination,
    so jobs are handled uniformly.
    """
    matrix = (job.get("strategy") or {}).get("matrix") or {}
    if not isinstance(matrix, dict):
        # A matrix built from an expression (`matrix: ${{ fromJson(...) }}`)
        # cannot be expanded statically. Treated as one nameless combination
        # so the job is still scanned, rather than skipped outright.
        matrix = {}
    keys = [
        k
        for k, v in matrix.items()
        if k not in ("include", "exclude") and isinstance(v, list)
    ]
    if not keys and matrix.get("include"):
        return [dict(entry) for entry in matrix["include"] if isinstance(entry, dict)]

    combos = [
        dict(zip(keys, values, strict=True))
        for values in itertools.product(*(matrix[k] for k in keys))
    ] or [{}]

    for removed in matrix.get("exclude") or []:
        if isinstance(removed, dict):
            # A partial exclude removes every combination it matches on the
            # keys it names, leaving the rest alone.
            combos = [
                c for c in combos if any(c.get(k) != v for k, v in removed.items())
            ]

    for extra in matrix.get("include") or []:
        if not isinstance(extra, dict):
            continue
        # Compatible == does not overwrite any *original axis* value. An
        # include key absent from the axes always merges; one that restates
        # the axis value it already has merges too.
        merged_into_any = False
        for combo in combos:
            if all(k not in keys or combo.get(k) == v for k, v in extra.items()):
                combo.update(extra)
                merged_into_any = True
        if not merged_into_any:
            combos.append(dict(extra))
    return combos


def _context(combo: dict[str, Any]) -> dict[str, Any]:
    """The expression context one matrix combination sees, including the
    `runner.os` GitHub derives from the runner label rather than storing."""
    ctx: dict[str, Any] = {f"matrix.{k}": str(v) for k, v in combo.items()}
    if "os" in combo:
        ctx["runner.os"] = runner_os_for(str(combo["os"]))
    return ctx


def _steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    """A job's steps, skipping any malformed non-mapping entry."""
    return [s for s in (job.get("steps") or []) if isinstance(s, dict)]


def _pytest_arguments(step: dict[str, Any]) -> str:
    """Everything in one step that can hand pytest an argument: its `run:`
    body and its `env:` values.

    The env half is not hypothetical. integration.yml routes its lanes through
    `scripts/verify.py` steps and adds coverage with `PYTEST_ADDOPTS`, which
    pytest reads from the environment -- so a `run:`-only scan saw no producer
    there at all, and this guard passed by not looking.
    """
    parts = []
    if isinstance(step.get("run"), str):
        parts.append(step["run"])
    env = step.get("env")
    if isinstance(env, dict):
        parts.extend(str(v) for v in env.values())
    return "\n".join(parts)


def _orphaned_reports() -> list[str]:
    """Every (workflow, job, matrix combination) that writes a coverage
    report no step in the same combination reads."""
    findings = []
    for path in workflow_paths():
        doc = _yaml_fast.safe_load(read_repo_text(path))
        for job_name, job in ((doc or {}).get("jobs") or {}).items():
            if not isinstance(job, dict):
                continue
            steps = _steps(job)
            for combo in _matrix_combinations(job):
                ctx = _context(combo)
                for step in steps:
                    run = _pytest_arguments(step)
                    if not run:
                        continue
                    if not condition_holds(step.get("if"), ctx):
                        continue
                    for report in _reports_written(run):
                        if not _has_consumer(steps, step, report, ctx):
                            findings.append(
                                f"{path.name}::{job_name} {combo or '(no matrix)'} "
                                f"writes {report} but nothing reads it here"
                            )
    return findings


def _has_consumer(
    steps: list[dict[str, Any]],
    producer: dict[str, Any],
    report: str,
    ctx: dict[str, Any],
) -> bool:
    """Whether some *other* step that runs under *ctx* names *report*.

    An upload action, an artifact upload, or any step referencing the file
    all count — the rule is that the measurement is read, not how."""
    for step in steps:
        if step is producer:
            continue
        condition = step.get("if")
        if isinstance(condition, str):
            # This path starts after the producer wrote the report. A guard
            # checking that particular file can therefore succeed.
            condition = re.sub(
                rf"\bhashFiles\(\s*'{re.escape(report)}'\s*\)\s*!=\s*''",
                "true",
                condition,
            )
        if not condition_holds(condition, ctx):
            continue
        if report in yaml.safe_dump(step):
            return True
    return False


def test_consumer_can_guard_on_the_written_report() -> None:
    producer = {"run": "pytest --cov-report=xml:report.xml"}
    consumer = {
        "if": "${{ runner.os == 'Linux' && hashFiles('report.xml') != '' }}",
        "with": {"files": "report.xml"},
    }
    assert _has_consumer(
        [producer, consumer], producer, "report.xml", {"runner.os": "Linux"}
    )
    assert not _has_consumer(
        [producer, consumer], producer, "report.xml", {"runner.os": "macOS"}
    )


def test_every_written_coverage_report_has_a_consumer() -> None:
    """The invariant itself: instrumentation must have a reader."""
    orphaned = _orphaned_reports()
    assert not orphaned, (
        "coverage instrumentation costs ~60% wall time on the lane carrying "
        "it, so a report with no reader is pure loss. Either give it a "
        "consumer (an upload, an artifact, a gate) or stop collecting it — "
        f"keeping the tests either way: {orphaned}"
    )


def test_the_survey_actually_finds_coverage_producers() -> None:
    """Guards the scan: a parsing change that matched no producer would make
    the assertion above vacuously true."""
    producers = 0
    for path in workflow_paths():
        producers += len(_reports_written(read_repo_text(path)))
    assert producers >= 2, (
        f"found {producers} coverage producers; expected the known lanes"
    )


def test_a_producer_in_step_env_is_surveyed() -> None:
    """`PYTEST_ADDOPTS` in a step's `env:` hands pytest `--cov` as surely as
    the `run:` line does; a `run:`-only survey would miss the integration
    lane's producer entirely and pass vacuously."""
    via_env = {
        "env": {"PYTEST_ADDOPTS": "-n auto --cov=abicheck --cov-report=xml:i.xml"},
        "run": "python scripts/verify.py --profile full --only integration",
    }
    assert _reports_written(_pytest_arguments(via_env)) == ["i.xml"]
    assert _reports_written(_pytest_arguments({"run": "pytest -q"})) == []
    assert _pytest_arguments({"uses": "codecov/codecov-action"}) == ""


def test_a_platform_scoped_consumer_does_not_cover_every_platform() -> None:
    """The property that makes this check per-combination rather than per
    file, pinned directly.

    A file-level check — "some step somewhere names this report" — passes on
    exactly the defect this module was written to catch: a real consumer,
    gated to one platform, while the producer runs on two.
    """
    steps = [
        {"if": "runner.os != 'Windows'", "run": "pytest --cov-report=xml:c.xml"},
        {
            "if": "matrix.os == 'ubuntu-24.04'",
            "uses": "codecov/codecov-action",
            "with": {"files": "c.xml"},
        },
    ]
    linux = _context({"os": "ubuntu-24.04"})
    macos = _context({"os": "macos-latest"})
    assert _has_consumer(steps, steps[0], "c.xml", linux)
    assert not _has_consumer(steps, steps[0], "c.xml", macos)


class TestMatrixExpansionFollowsGitHub:
    """`_matrix_combinations` decides which legs the guard above inspects, so
    a leg it invents or loses is a finding invented or lost.

    Stated as its own contract rather than only through the workflows this
    repository happens to have today: neither `exclude` nor a *compatible*
    `include` appears in the current tree, so every assertion here would be
    unreachable from the real workflows -- which is precisely why the
    behaviour was wrong and nothing noticed (CodeRabbit review).
    """

    def test_the_cross_product_is_every_axis_combination(self) -> None:
        combos = _matrix_combinations(
            {"strategy": {"matrix": {"os": ["a", "b"], "py": ["1", "2"]}}}
        )
        assert sorted(map(str, combos)) == sorted(
            str({"os": o, "py": p}) for o in ("a", "b") for p in ("1", "2")
        )

    def test_a_job_without_a_matrix_is_one_nameless_combination(self) -> None:
        assert _matrix_combinations({}) == [{}]

    def test_an_include_adding_a_new_key_merges_into_every_combination(self) -> None:
        """GitHub merges rather than appends here. Appending produced a
        standalone `{'cov': True}` leg with no `os` at all, which the guard
        would then evaluate every `if:` against."""
        combos = _matrix_combinations(
            {"strategy": {"matrix": {"os": ["a", "b"], "include": [{"cov": True}]}}}
        )
        assert combos == [{"os": "a", "cov": True}, {"os": "b", "cov": True}]

    def test_an_include_restating_an_axis_value_merges_only_there(self) -> None:
        combos = _matrix_combinations(
            {
                "strategy": {
                    "matrix": {"os": ["a", "b"], "include": [{"os": "a", "cov": True}]}
                }
            }
        )
        assert combos == [{"os": "a", "cov": True}, {"os": "b"}]

    def test_an_include_overwriting_an_axis_value_is_appended(self) -> None:
        """The one shape this repository does use: `ci.yml` adds windows and
        macOS legs to an `os: [ubuntu-latest]` axis."""
        combos = _matrix_combinations(
            {
                "strategy": {
                    "matrix": {"os": ["a"], "include": [{"os": "z", "cov": True}]}
                }
            }
        )
        assert combos == [{"os": "a"}, {"os": "z", "cov": True}]

    def test_a_partial_exclude_removes_every_combination_it_matches(self) -> None:
        combos = _matrix_combinations(
            {
                "strategy": {
                    "matrix": {
                        "os": ["a", "b"],
                        "py": ["1", "2"],
                        "exclude": [{"os": "a"}],
                    }
                }
            }
        )
        assert combos == [{"os": "b", "py": "1"}, {"os": "b", "py": "2"}]

    def test_exclude_is_applied_before_include(self) -> None:
        """GitHub's documented order. Reversing it would let an include
        resurrect a leg the author excluded."""
        combos = _matrix_combinations(
            {
                "strategy": {
                    "matrix": {
                        "os": ["a", "b"],
                        "exclude": [{"os": "a"}],
                        "include": [{"cov": True}],
                    }
                }
            }
        )
        assert combos == [{"os": "b", "cov": True}]

    def test_the_real_unit_tests_matrices_expand_to_their_legs(self) -> None:
        """The live matrices: three canonical coverage shards, and three
        other-OS matrix cells -- each leg is where a producer/consumer pair is
        checked, so a mis-expansion would silently skip one."""
        doc = _yaml_fast.safe_load(read_repo_text(WORKFLOW_DIR / "ci.yml"))
        shards = _matrix_combinations(doc["jobs"]["unit-tests"])
        assert [(c["python-version"], c["shard"]) for c in shards] == [
            ("3.14", 1),
            ("3.14", 2),
            ("3.14", 3),
        ]
        job = doc["jobs"]["unit-tests-other-os"]
        matrix = job["strategy"]["matrix"]
        crons = [entry["cron"] for entry in (doc.get("on") or doc[True])["schedule"]]
        # Each night one system, and both on the other events.
        *nights, both = map(json.loads, re.findall(r"'(\[.*?\])'", matrix["os"]))
        assert re.findall(r"schedule == '([^']+)'", matrix["os"]) == crons
        assert sorted(sum(nights, [])) == sorted(both)
        days = [cron.split()[4].split(",") for cron in crons]
        assert sorted(sum(days, [])) == list("0123456")
        other = _matrix_combinations({"strategy": {"matrix": {**matrix, "os": both}}})
        assert [(c["os"], c["python-version"], c["shard"]) for c in other] == [
            ("windows-latest", "3.14", 1),
            ("macos-latest", "3.14", 1),
            ("macos-latest", "3.14", 2),
        ]
        (shard_arg,) = {
            step["env"]["SHARD_ARG"]
            for step in job["steps"]
            if "SHARD_ARG" in step.get("env", {})
        }
        assert shard_arg == (
            "${{ matrix.os == 'macos-latest' "
            "&& format('--collect-partition={0}/2', matrix.shard) || '' }}"
        )


def test_a_data_only_coverage_run_is_a_producer_too() -> None:
    """`--cov-report=` (empty) writes only the `.coverage` data file; the
    sharded canonical lane relies on it, so the survey must see it -- else a
    shard whose data nobody uploads would pass the consumer check unseen."""
    assert _reports_written("pytest tests/ --cov=abicheck --cov-report=") == [
        ".coverage"
    ]
    assert _reports_written("pytest --cov-report= -q") == [".coverage"]
    assert _reports_written("pytest --cov-report=xml") == ["coverage.xml"]
    assert _reports_written("pytest --cov-report=term:skip-covered") == []


def test_the_live_shards_are_surveyed_as_data_producers() -> None:
    doc = _yaml_fast.safe_load(read_repo_text(WORKFLOW_DIR / "ci.yml"))
    runs = " ".join(str(s.get("run", "")) for s in _steps(doc["jobs"]["unit-tests"]))
    assert ".coverage" in _reports_written(runs)
