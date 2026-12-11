# SPDX-License-Identifier: Apache-2.0
"""``project capture-baselines`` and ``project prepare-frontends``.

Both read the ``compare-clients`` matrix through the one loader
(:mod:`abicheck.workflows.client_matrix_spec`) and resolve each library's
header profile through the same ``profile-map`` selection.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

import click

from ...errors import SnapshotError

if TYPE_CHECKING:
    from abicheck.workflows.client_matrix_spec import ClientMatrix


def _load(matrix: Path, *, require_baselines: bool) -> ClientMatrix:
    from abicheck.workflows.client_matrix_spec import (
        ClientMatrixError,
        load_client_matrix,
    )

    try:
        return load_client_matrix(matrix, require_baselines=require_baselines)
    except ClientMatrixError as exc:
        raise click.UsageError(str(exc)) from exc


@click.command("capture-baselines")
@click.argument("sdk", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.argument("matrix", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "-o",
    "--output",
    required=True,
    type=click.Path(dir_okay=False, path_type=Path),
    help="Baseline archive to write once every client capture is validated.",
)
@click.option("--label", help="Source revision recorded in every client capture.")
@click.option(
    "--build-gcc-plugin",
    is_flag=True,
    help="Build a missing native GCC plugin for a profile that selects native GCC.",
)
@click.option(
    "--receipt",
    type=click.Path(dir_okay=False, path_type=Path),
    help="Write the per-client, per-library coverage as JSON.",
)
def capture_baselines_cmd(
    sdk: Path,
    matrix: Path,
    output: Path,
    label: str | None,
    build_gcc_plugin: bool,
    receipt: Path | None,
) -> None:
    """Capture and validate every client baseline the MATRIX declares.

    \b
    Uses the compare-clients matrix: its config, client names and
    profile-map. Clients with a baseline-member, or more than one client,
    produce one shared archive keyed by baseline-member (else client name);
    a single client without one produces a plain BundleFacts archive.
    """
    from abicheck.workflows.bundle_facts_library_overrides import (
        BundleFactsLibraryOverridesError,
    )
    from abicheck.workflows.client_baseline_capture import (
        BaselineCaptureError,
        capture_client_baselines,
    )
    from abicheck.workflows.client_frontends import ClientFrontendError

    spec = _load(matrix, require_baselines=False)
    if receipt is not None and receipt.resolve() in {output.resolve(), *spec.inputs}:
        raise click.UsageError(
            f"--receipt {receipt} would overwrite the baseline or a matrix input"
        )
    try:
        result = capture_client_baselines(
            spec,
            sdk,
            output,
            label=label,
            build_gcc_plugin=build_gcc_plugin,
            notify=lambda line: click.echo(line, err=True),
        )
    except BundleFactsLibraryOverridesError as exc:
        raise click.UsageError(str(exc)) from exc
    except (
        BaselineCaptureError,
        ClientFrontendError,
        SnapshotError,
        OSError,
        ValueError,
    ) as exc:
        raise click.ClickException(str(exc)) from exc
    if receipt is not None:
        receipt.write_text(
            json.dumps(result.to_dict(), indent=2) + "\n", encoding="utf-8"
        )
    for client in result.clients:
        frontends = sorted(
            {f"{v['profile']}:{v['frontend']}" for v in client.libraries.values()}
        )
        click.echo(
            f"{client.client}: {len(client.libraries)} libraries "
            f"({', '.join(frontends)}) -> {client.member}",
            err=True,
        )
    click.echo(str(output))


@click.command("prepare-frontends")
@click.argument("matrix", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--build-gcc-plugin",
    is_flag=True,
    help="Build the native GCC plugin when no compatible one is installed.",
)
@click.option(
    "--list-gcc",
    is_flag=True,
    help="Only print each native GCC compiler and its plugin-dev package, tab-separated.",
)
def prepare_frontends_cmd(matrix: Path, build_gcc_plugin: bool, list_gcc: bool) -> None:
    """Check (and optionally prepare) the header frontends a MATRIX selects.

    \b
    Fails naming the client, library, compiler and missing dependency.
    A matrix without native GCC profiles needs no GCC plugin.
    """
    from abicheck.workflows.bundle_facts_library_overrides import (
        BundleFactsLibraryOverridesError,
    )
    from abicheck.workflows.client_frontends import (
        ClientFrontendError,
        check_client_frontends,
        gcc_plugin_dev_package,
        resolve_client_libraries,
    )

    spec = _load(matrix, require_baselines=False)
    try:
        if list_gcc:
            compilers = sorted(
                {
                    item.compiler or "g++"
                    for client in spec.clients
                    for item in resolve_client_libraries(client).values()
                    if item.native_gcc
                }
            )
            for compiler in compilers:
                click.echo(f"{compiler}\t{gcc_plugin_dev_package(compiler)}")
            return
        plugins = check_client_frontends(
            spec.clients, build_gcc_plugin=build_gcc_plugin
        )
    except BundleFactsLibraryOverridesError as exc:
        raise click.UsageError(str(exc)) from exc
    except (ClientFrontendError, SnapshotError, OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    if not plugins:
        click.echo("No native GCC profile selected; no GCC plugin needed", err=True)
    for compiler, plugin in sorted(plugins.items()):
        click.echo(f"{compiler}: {plugin}")
