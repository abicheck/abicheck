# SPDX-License-Identifier: Apache-2.0
"""Compare a candidate SDK against each client's release baseline."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import click
import yaml

from ....cli import main
from ....deadline import run_bounded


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
def compare_clients(
    sdk: Path, matrix: Path, reports: Path, policy: str | None, new_label: str | None
) -> None:
    """Compare one installed SDK across the clients in a YAML matrix."""
    try:
        clients = yaml.safe_load(matrix.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise click.ClickException(str(exc)) from exc
    if not isinstance(clients, dict) or not clients:
        raise click.UsageError("Expected a nonempty mapping of client names")
    commands = []
    inputs = {matrix.resolve()}
    for name, spec in clients.items():
        if not isinstance(name, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_.-]*", name
        ):
            raise click.UsageError(f"Invalid client name {name!r}")
        if not isinstance(spec, dict) or set(spec) != {"baseline", "config"}:
            raise click.UsageError(f"{name}: expected baseline and config")
        paths = {}
        for key, value in spec.items():
            if not isinstance(value, str) or not (matrix.parent / value).is_file():
                raise click.UsageError(f"{name}: invalid {key} file {value!r}")
            paths[key] = matrix.parent / value
            inputs.add(paths[key].resolve())
        args = [
            sys.executable,
            "-m",
            "abicheck",
            "compare",
            str(paths["baseline"]),
            str(sdk),
            "--config",
            str(paths["config"]),
            "--depth",
            "headers",
            "-o",
            f"markdown={reports / name}.md",
            "-o",
            f"json={reports / name}.json",
        ]
        if policy:
            args.extend(["--policy", policy])
        if new_label:
            args.extend(["--label", f"new={new_label}"])
        commands.append((name, args))
    for name, _ in commands:
        for suffix in ("md", "json"):
            output = reports / f"{name}.{suffix}"
            if output.resolve() in inputs:
                raise click.UsageError(f"Report would overwrite an input: {output}")
    reports.mkdir(parents=True, exist_ok=True)
    status = 0
    with tempfile.TemporaryDirectory(prefix="abicheck-clients-") as cache:
        env = dict(
            os.environ,
            ABICHECK_TEMPORARY_SNAPSHOT_DIR=cache,
            ABICHECK_SNAPSHOT_CACHE_WRITE="1",
        )
        for name, args in commands:
            click.echo(f"Comparing client {name}", err=True)
            try:
                code = run_bounded(args, env=env, timeout=6 * 60 * 60).returncode
            except subprocess.TimeoutExpired:
                click.echo(f"Client {name} exceeded the six-hour CI timeout", err=True)
                code = 124
            status = max(status, code if code >= 0 else 128 - code)
    raise SystemExit(status)
