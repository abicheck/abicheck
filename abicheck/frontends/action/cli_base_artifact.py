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

"""Commands behind ``actions/fetch-base-artifact``.

A sibling of :mod:`abicheck.frontends.action.cli`, registered on the same
group. No network I/O: the Action's shell runs ``git`` and the GitHub API
calls; the base commit is chosen by the shared ``select-base`` command and
every artifact decision is :func:`~.main_snapshot.resolve_snapshot`'s.
"""

from __future__ import annotations

import sys
from pathlib import Path

import click

from .base_artifact import (
    artifact_outcome_message,
    unseen_producer_runs,
    validate_artifact_name,
)
from .cli_base import EXIT_REFUSED, _read_json, action_cli
from .cli_main_snapshot import _emit, _rows
from .main_snapshot import DeltaOutcome, SnapshotExpectation, resolve_snapshot


@action_cli.command("resolve-base-artifact")
@click.argument("artifacts", type=click.Path(exists=True, path_type=Path))
@click.argument("runs", type=click.Path(exists=True, path_type=Path))
@click.option("--repository", required=True)
@click.option("--workflow", required=True)
@click.option("--branch", required=True)
@click.option("--base-sha", required=True)
@click.option("--artifact-name", required=True)
@click.option("--lookup-failed", is_flag=True, default=False)
@click.option(
    "--publisher-job",
    "publisher_jobs",
    multiple=True,
    help="Job name (as the jobs API reports it) whose success publishes the artifact.",
)
@click.option(
    "--publisher-step",
    default="",
    help="Step name whose success in each --publisher-job publishes the artifact.",
)
@click.option(
    "--jobs-dir",
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    default=None,
    help="Directory of <run-id>.json jobs responses (needed with --publisher-job).",
)
@click.option("--github-output", type=click.Path(path_type=Path), default=None)
def resolve_base_artifact_cmd(
    artifacts: Path,
    runs: Path,
    repository: str,
    workflow: str,
    branch: str,
    base_sha: str,
    artifact_name: str,
    lookup_failed: bool,
    publisher_jobs: tuple[str, ...],
    publisher_step: str,
    jobs_dir: Path | None,
    github_output: Path | None,
) -> None:
    """Pick the CI artifact --artifact-name built from --base-sha.

    ARTIFACTS is an ``actions/artifacts?name=`` response, RUNS the producer
    workflow's runs at that SHA in every status. An artifact a trusted run
    already uploaded is accepted while that run is still in progress (its
    tests may run after the upload). With --publisher-job, the named jobs'
    conclusions in each run's latest attempt (JOBS_DIR/<run-id>.json) decide
    instead of the run's. --publisher-step selects a required step inside
    each named job. Exit 3 with an outcome when none.
    """
    try:
        validate_artifact_name(artifact_name)
    except ValueError as exc:
        raise click.UsageError(str(exc)) from exc
    jobs = [job.strip() for job in publisher_jobs if job.strip()]
    step = publisher_step.strip()
    if publisher_step and not step:
        raise click.UsageError("--publisher-step needs a nonblank step name")
    if step and not jobs:
        raise click.UsageError("--publisher-step needs --publisher-job")
    if jobs and jobs_dir is None:
        raise click.UsageError("--publisher-job needs --jobs-dir")
    jobs_by_run: dict[str, object] = {}
    if jobs_dir is not None:
        for path in sorted(jobs_dir.glob("*.json")):
            try:
                jobs_by_run[path.stem] = _read_json(path)
            except click.ClickException:
                continue  # unreadable == not supplied: that run cannot publish
    resolution = resolve_snapshot(
        _rows(artifacts, "artifacts"),
        _rows(runs, "workflow_runs"),
        SnapshotExpectation(
            repository=repository,
            workflow=workflow,
            branch=branch,
            base_sha=base_sha,
            artifact_name=artifact_name,
            allow_merge_group=True,
        ),
        lookup_failed=lookup_failed,
        accept_in_progress=True,
        publisher_jobs=tuple(jobs),
        publisher_step=step,
        jobs_by_run=jobs_by_run,
    )
    for line in resolution.rejected:
        click.echo(f"  rejected {line}", err=True)
    message = artifact_outcome_message(
        resolution.outcome.value,
        name=artifact_name,
        workflow=Path(workflow).name,
        sha=base_sha,
        branch=branch,
        run=resolution.run_id,
    )
    if resolution.producer_run_id:
        message += f" Check https://github.com/{repository}/actions/runs/{resolution.producer_run_id}."
    _emit(
        github_output,
        outcome=resolution.outcome.value,
        artifact_id=resolution.artifact_id,
        run_id=resolution.run_id,
        message=message,
    )
    click.echo(resolution.message)
    if resolution.outcome is not DeltaOutcome.RESOLVED:
        sys.exit(EXIT_REFUSED)


@action_cli.command("base-artifact-message")
@click.option("--outcome", required=True)
@click.option("--artifact-name", required=True)
@click.option("--workflow", required=True)
@click.option("--base-sha", default="")
@click.option("--branch", default="main")
@click.option("--run-id", default="")
def base_artifact_message_cmd(
    outcome: str,
    artifact_name: str,
    workflow: str,
    base_sha: str,
    branch: str,
    run_id: str,
) -> None:
    """Print the one-line message for OUTCOME (e.g. ``download_failed``)."""
    try:
        click.echo(
            artifact_outcome_message(
                outcome,
                name=artifact_name,
                workflow=Path(workflow).name,
                sha=base_sha,
                branch=branch,
                run=run_id,
            )
        )
    except ValueError as exc:
        raise click.UsageError(str(exc)) from exc


@action_cli.command("unseen-producer-runs")
@click.argument("artifacts", type=click.Path(exists=True, path_type=Path))
@click.argument("runs", type=click.Path(exists=True, path_type=Path))
@click.option("--base-sha", required=True)
def unseen_producer_runs_cmd(artifacts: Path, runs: Path, base_sha: str) -> None:
    """Exit 0 (printing the run ids) when an artifact built from --base-sha
    names a run RUNS does not list -- a producer that started after the runs
    lookup -- else exit 3. Artifacts of other commits never count."""
    unseen = unseen_producer_runs(
        _rows(artifacts, "artifacts"), _rows(runs, "workflow_runs"), base_sha
    )
    for run_id in unseen:
        click.echo(run_id)
    if not unseen:
        sys.exit(EXIT_REFUSED)
