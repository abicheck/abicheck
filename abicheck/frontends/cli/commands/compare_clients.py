# SPDX-License-Identifier: Apache-2.0
"""Compare a candidate SDK against each client's release baseline."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import click
from yaml import YAMLError

from ....cli import main
from ....model.yaml_strict import load_strict_yaml
from ....workflows.client_matrix import ClientProfile, run_client_matrix


@main.command("compare-clients")
@click.argument("sdk", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.argument("matrix", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--reports",
    required=True,
    type=click.Path(file_okay=False, path_type=Path),
    help="Directory for each client’s Markdown and JSON reports.",
)
@click.option("--policy", type=str, help="Comparison policy shared by all clients.")
@click.option("--new-label", help="Candidate revision recorded for every capture.")
@click.option(
    "--jobs",
    type=click.IntRange(1),
    default=1,
    show_default=True,
    help="Maximum concurrent client comparisons, capped by available memory.",
)
@click.option(
    "--job-memory-gib",
    type=click.FloatRange(0.25, 1024),
    default=6.0,
    show_default=True,
    help="Estimated peak GiB per concurrent comparison.",
)
def compare_clients(
    sdk: Path,
    matrix: Path,
    reports: Path,
    policy: str | None,
    new_label: str | None,
    jobs: int,
    job_memory_gib: float,
) -> None:
    """Compare one installed SDK across the clients in a YAML matrix."""
    try:
        specs = load_strict_yaml(matrix.read_text(encoding="utf-8"), error=ValueError)
    except (OSError, ValueError, YAMLError) as exc:
        raise click.ClickException(str(exc)) from exc
    if not isinstance(specs, dict) or not specs:
        raise click.UsageError("Expected a nonempty mapping of client names")
    clients = []
    inputs = {matrix.resolve()}
    if policy and Path(policy).is_file():
        inputs.add(Path(policy).resolve())
    for name, spec in specs.items():
        if not isinstance(name, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_.-]*", name
        ):
            raise click.UsageError(f"Invalid client name {name!r}")
        if not isinstance(spec, dict) or set(spec) - {"baseline-member"} != {
            "baseline",
            "config",
        }:
            raise click.UsageError(
                f"{name}: expected baseline, config and optional baseline-member"
            )
        paths = {}
        for key in ("baseline", "config"):
            value = spec[key]
            if not isinstance(value, str) or not (matrix.parent / value).is_file():
                raise click.UsageError(f"{name}: invalid {key} file {value!r}")
            paths[key] = matrix.parent / value
            inputs.add(paths[key].resolve())
        member = spec.get("baseline-member")
        if "baseline-member" in spec and (
            not isinstance(member, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", member)
        ):
            raise click.UsageError(
                f"{name}: baseline-member must be an archive filename"
            )
        clients.append(ClientProfile(name, paths["baseline"], paths["config"], member))
    for client in clients:
        for suffix in ("md", "json"):
            output = reports / f"{client.name}.{suffix}"
            if output.resolve() in inputs:
                raise click.UsageError(f"Report would overwrite an input: {output}")
    reports.mkdir(parents=True, exist_ok=True)
    codes = run_client_matrix(
        clients,
        sdk=sdk,
        reports=reports,
        policy=policy,
        new_label=new_label,
        jobs=jobs,
        job_memory_gib=job_memory_gib,
        notify=lambda line: click.echo(line, err=True),
    )
    _write_summary(clients, codes, reports)
    raise SystemExit(max(codes))


def _write_summary(
    clients: list[ClientProfile], codes: list[int], reports: Path
) -> None:
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if not target:
        return
    rows = [
        "### ABI compatibility by client",
        "",
        "| Client | Libraries compared / listed | Scope | Verdict | Exit and reason | Report |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for client, code in zip(clients, codes, strict=True):
        name = client.name
        path = reports / f"{name}.json"
        try:
            # perf-ok: each client has a distinct report, read once for the summary.
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            rows.append(
                f"| {name} | — | unavailable | — | {code} (comparison did not produce JSON) | — |"
            )
            continue
        outcome = data.get("run_outcome") or {}
        decision = data.get("exit") or data.get("exit_decision") or {}
        libraries = data.get("libraries") or []
        compared = sum(
            entry.get("verdict")
            in {
                "NO_CHANGE",
                "COMPATIBLE",
                "COMPATIBLE_WITH_RISK",
                "API_BREAK",
                "BREAKING",
                "UNCONFIRMED",
            }
            for entry in libraries
        )
        reasons = ", ".join(decision.get("reasons") or ())
        if not reasons:
            reasons = outcome.get("operational") or (
                "comparison failed" if code else "pass"
            )
        report_path = (reports / f"{name}.md").as_posix()
        report_path = report_path.replace("|", "&#124;").replace("`", "&#96;")
        rows.append(
            f"| {name} | {compared}/{len(libraries)} | {outcome.get('scope', 'complete')} | "
            f"{data['verdict']} | {code} ({reasons}) | `{report_path}` |"
        )
    with Path(target).open("a", encoding="utf-8") as stream:
        stream.write("\n".join([*rows, ""]) + "\n")
