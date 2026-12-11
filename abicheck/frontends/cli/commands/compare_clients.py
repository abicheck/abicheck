# SPDX-License-Identifier: Apache-2.0
"""Compare a candidate SDK against each client's release baseline."""

from __future__ import annotations

import json
import os
from pathlib import Path

import click

from ....cli import main
from ....errors import SnapshotError
from ....workflows.client_gate import (
    APPROVED_BREAK,
    BLOCKED_BREAK,
    FAILED,
    PASS,
    MatrixGate,
)
from ....workflows.client_matrix import ClientProfile, run_client_matrix

#: The matrix decision written beside the per-client reports.
GATE_FILE = "gate.json"

#: Environment variable whose value compare-clients copies into gate.json.
GATE_RUN_ID_ENV = "ABICHECK_GATE_RUN_ID"
_GATE_TEXT = {
    PASS: "pass — no blocking findings",
    APPROVED_BREAK: "pass with an approved ABI/API break (see the reports)",
    BLOCKED_BREAK: "fail — ABI/API break not approved",
    FAILED: "fail — analysis, coverage or report error",
}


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
@click.option(
    "--allow-breaking",
    is_flag=True,
    help="Pass when an ABI/API break is the only blocking cause; findings stay reported.",
)
@click.option(
    "--build-gcc-plugin",
    is_flag=True,
    help="Build a missing native GCC plugin for profiles that select native GCC.",
)
def compare_clients(
    sdk: Path,
    matrix: Path,
    reports: Path,
    policy: str | None,
    new_label: str | None,
    jobs: int,
    job_memory_gib: float,
    allow_breaking: bool,
    build_gcc_plugin: bool,
) -> None:
    """Compare one installed SDK across the clients in a YAML matrix.

    \b
    The gate covers every client the matrix declares. --allow-breaking
    passes a run whose only blocking cause is an ABI/API break; a missing
    report or library, incomplete scope, non-comparable inputs or a crashed
    checker still fail. Reports keep the original verdicts either way.
    """
    from ....workflows.bundle_facts_library_overrides import (
        BundleFactsLibraryOverridesError,
    )
    from ....workflows.client_frontends import (
        ClientFrontendError,
        check_client_frontends,
        resolve_client_libraries,
    )
    from ....workflows.client_gate import evaluate_matrix
    from ....workflows.client_matrix_spec import ClientMatrixError, load_client_matrix

    try:
        spec = load_client_matrix(matrix)
    except ClientMatrixError as exc:
        raise click.UsageError(str(exc)) from exc
    clients = list(spec.clients)
    inputs = set(spec.inputs)
    if policy and Path(policy).is_file():
        inputs.add(Path(policy).resolve())
    gate_path = reports / GATE_FILE
    if gate_path.resolve() in inputs:
        raise click.UsageError(f"Matrix gate would overwrite an input: {gate_path}")
    for client in clients:
        if f"{client.name}.json".casefold() == GATE_FILE.casefold():
            raise click.UsageError(
                f"Client name {client.name!r} is reserved for the matrix gate"
            )
        for suffix in ("md", "json"):
            output = reports / f"{client.name}.{suffix}"
            if output.resolve() in inputs:
                raise click.UsageError(f"Report would overwrite an input: {output}")
    # A stale gate from an earlier run must never stand for this one.
    gate_path.unlink(missing_ok=True)
    try:
        expected = {
            client.name: frozenset(resolve_client_libraries(client))
            for client in clients
        }
        check_client_frontends(clients, build_gcc_plugin=build_gcc_plugin)
    except BundleFactsLibraryOverridesError as exc:
        raise click.UsageError(str(exc)) from exc
    except (ClientFrontendError, SnapshotError, OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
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
    gate = evaluate_matrix(
        [c.name for c in clients],
        codes,
        reports,
        expected,
        allow_breaking=allow_breaking,
    )
    gate_doc = gate.to_dict()
    # A caller (the compare-clients Action) can tag the gate with a token of
    # its own run, so it never mistakes a gate.json left by an earlier run.
    run_id = os.environ.get(GATE_RUN_ID_ENV)
    if run_id:
        gate_doc["run_id"] = run_id
    gate_path.write_text(json.dumps(gate_doc, indent=2) + "\n", encoding="utf-8")
    _write_summary(clients, codes, reports, gate)
    click.echo(f"Client matrix gate: {gate.status} (exit {gate.code})", err=True)
    for result in gate.clients:
        if result.problems:
            click.echo(f"  {result.client}: {'; '.join(result.problems)}", err=True)
    raise SystemExit(gate.code if allow_breaking else max(max(codes), gate.code))


def _write_summary(
    clients: list[ClientProfile], codes: list[int], reports: Path, gate: MatrixGate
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
    rows.extend(["", f"**Gate:** {_GATE_TEXT[gate.status]}"])
    with Path(target).open("a", encoding="utf-8") as stream:
        stream.write("\n".join([*rows, ""]) + "\n")
