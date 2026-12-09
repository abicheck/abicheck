# SPDX-License-Identifier: Apache-2.0
"""Pack captured client baselines for the SDK comparison matrix."""

from __future__ import annotations

from pathlib import Path

import click

from ...errors import SnapshotError
from ...workflows.storage import DEFAULT_PACK_JSON_NODES, pack_client_baselines


@click.command("pack-baselines")
@click.argument("output", type=click.Path(dir_okay=False, path_type=Path))
@click.argument(
    "baselines",
    nargs=-1,
    required=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
)
@click.option(
    "--max-json-nodes",
    type=click.IntRange(min=1),
    default=DEFAULT_PACK_JSON_NODES,
    show_default=True,
    help="JSON allocation budget for each input library snapshot.",
)
def pack_baselines_cmd(
    output: Path, baselines: tuple[Path, ...], max_json_nodes: int
) -> None:
    """Pack BundleFacts archives, keyed by their filenames, for compare-clients."""
    try:
        pack_client_baselines(output, baselines, max_json_nodes=max_json_nodes)
    except (OSError, ValueError, SnapshotError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Packed {len(baselines)} client baselines into {output}")
