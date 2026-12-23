# Copyright 2026 Nikolay Petrov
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

"""CLI — full-stack dependency commands (the ``deps`` group).

``deps tree`` resolves a single binary's dependency closure and symbol bindings;
``deps compare`` diffs a binary's full dependency stack across two environments
(the capability the standalone ``stack-check`` command used to provide, folded in
here). Split out of :mod:`abicheck.cli` to keep that module under the
AI-readiness file-size limit. Imported for side-effect at the bottom of
:mod:`abicheck.cli` so the ``@main.group(...)`` / ``@deps_group.command(...)``
decorators run.
"""

from __future__ import annotations

import sys
from pathlib import Path

import click

from .cli import main
from .cli_options import export_options, verbose_option
from .cli_resolve import _detect_binary_format
from .errors import SnapshotError
from .frontends.cli.options.export import ExportSet, reject_dry_run_with_exports
from .frontends.cli.options.params import SidedPathParam
from .frontends.cli.run_input_errors import snapshot_click_error
from .frontends.cli.runtime import _setup_verbosity, emit_export_set
from .report.stack import DEFAULTED_ROOT_NOTE, environment_root_label
from .stack_checker import under_sysroot
from .workflows.elf_dependency_resolver import missing_search_paths


def _reject_missing_search_paths(
    search_paths: tuple[Path, ...], roots: tuple[Path | None, ...]
) -> None:
    """Refuse a ``--search-path`` that exists neither inside a root nor on the host."""
    missing = missing_search_paths(search_paths, roots)
    if missing:
        raise click.BadParameter(
            f"Path {str(missing[0])!r} does not exist.", param_hint="--search-path"
        )


@main.group("deps")
def deps_group() -> None:
    """Inspect a binary's shared-library dependency stack.

    \b
    Subcommands:
      tree     Resolve one binary's dependency closure and symbol bindings.
      compare  Diff a binary's full dependency stack across two environments.
    """


@deps_group.command("tree")
@click.argument("binary", type=click.Path(exists=True, path_type=Path))
@click.option(
    "--search-path",
    "search_paths",
    multiple=True,
    type=click.Path(path_type=Path),
    help="Additional directory to search for shared libraries. Searched inside "
    "--root when one is given.",
)
@click.option(
    "--root",
    "sysroot",
    type=click.Path(exists=True, path_type=Path),
    default=None,
    help="Sysroot prefix for cross/container analysis.",
)
@click.option(
    "--ld-library-path",
    "ld_library_path",
    default="",
    help="Simulated LD_LIBRARY_PATH (colon-separated).",
)
@export_options(["json", "markdown", "html"], default_format="markdown")
@click.option(
    "--dry-run",
    "dry_run",
    is_flag=True,
    default=False,
    help="Show the resolved binary, sysroot, search order, and loader "
    "inputs without walking/checking the full stack. Writes "
    "nothing; incompatible with -o/--output.",
)
@verbose_option
def deps_tree_cmd(
    binary: Path,
    search_paths: tuple[Path, ...],
    sysroot: Path | None,
    ld_library_path: str,
    exports: ExportSet,
    dry_run: bool,
    verbose: bool,
) -> None:
    """Show the resolved dependency tree and symbol binding status.

    Resolves the transitive closure of DT_NEEDED dependencies for BINARY
    using loader-accurate search order (RPATH/RUNPATH, LD_LIBRARY_PATH,
    default dirs) and reports symbol binding status.

    \b
    Exit codes:
      0  All dependencies resolved, all required symbols bound
      1  Missing dependencies or symbols (load would fail)

    \b
    Examples:
      abicheck deps tree ./build/libfoo.so
      abicheck deps tree /usr/bin/myapp -o json=deps.json
      abicheck deps tree ./app --root /path/to/container/rootfs
    """
    from .dry_run import DryRunResult, emit_dry_run, tool_status

    reject_dry_run_with_exports(dry_run, exports)
    _setup_verbosity(verbose)

    _reject_missing_search_paths(search_paths, (sysroot,))

    # Validated ahead of the --dry-run emit below (not just before the real
    # walk) -- a stat/magic-byte check is itself cheap, read-only resolution,
    # so a dry run must agree with the real run instead of reporting "ok" for
    # a non-ELF binary the real run immediately rejects (Codex review).
    fmt_detected = _detect_binary_format(binary)
    if fmt_detected != "elf":
        raise click.UsageError(
            f"deps tree requires an ELF binary; got "
            f"{fmt_detected or 'unknown format'}: {binary}"
        )

    if dry_run:
        dry_result = DryRunResult(command="deps tree")
        dry_result.add(
            "Inputs",
            f"binary: {binary} (detected format: {fmt_detected})",
            f"sysroot: {sysroot}" if sysroot else f"sysroot: / ({DEFAULTED_ROOT_NOTE})",
        )
        dry_result.add(
            "Build/source inputs",
            f"search path: {', '.join(str(p) for p in search_paths)}"
            if search_paths
            else None,
            f"LD_LIBRARY_PATH: {ld_library_path}" if ld_library_path else None,
        )
        dry_result.add("Tools and frontends", *tool_status("readelf", "ldd"))
        dry_result.add(
            "Output and exit-code behavior",
            f"exports: {', '.join(t.spelling or f'{t.fmt}=-' for t in exports.targets)}",
            "exit codes: 0 all resolved/bound, 1 missing dependency/symbol",
        )
        emit_dry_run(dry_result)

    from .stack_checker import check_single_env, exit_decision_for_stack_tree
    from .stack_report import stack_to_json, stack_to_markdown

    try:
        result = check_single_env(
            binary,
            search_paths=list(search_paths) or None,
            sysroot=sysroot,
            ld_library_path=ld_library_path,
        )
    except SnapshotError as exc:
        # An unreadable DSO export table in the closure: the binding status
        # would otherwise read every symbol it provides as missing.
        raise snapshot_click_error(exc) from exc

    def _render(fmt: str) -> str:
        if fmt == "json":
            return stack_to_json(result)
        if fmt == "html":
            from .stack_html import stack_to_html

            return stack_to_html(result)
        return stack_to_markdown(result)

    emit_export_set(exports, _render)

    # ADR-068 D6 / one-comparison-product.md Phase 8: the canonical
    # ExitDecision fold, not a hand-rolled check -- see that function's own
    # docstring for why this reproduces exit 0/1 bit-for-bit.
    decision = exit_decision_for_stack_tree(result)
    if decision.code:
        sys.exit(decision.code)


@deps_group.command("compare")
@click.argument("binary", type=click.Path(path_type=Path))
@click.option(
    "--root",
    "root",
    type=SidedPathParam(exists=True),
    multiple=True,
    metavar="[old=|new=]PATH",
    help="Sysroot for one environment: 'old=PATH' (the baseline) or 'new=PATH' "
    "(the candidate). A bare PATH sets both. Each side defaults to '/'.",
)
@click.option(
    "--search-path",
    "search_paths",
    multiple=True,
    type=click.Path(path_type=Path),
    help="Additional directory to search for shared libraries. Searched inside "
    "--root when one is given.",
)
@click.option(
    "--ld-library-path",
    "ld_library_path",
    default="",
    help="Simulated LD_LIBRARY_PATH (colon-separated).",
)
@export_options(["json", "markdown", "html"], default_format="markdown")
@click.option(
    "--dry-run",
    "dry_run",
    is_flag=True,
    default=False,
    help="Show old/new roots, resolved binary paths, and search order "
    "without running per-library ABI diffs. Writes nothing; "
    "incompatible with any -o export to a file.",
)
@verbose_option
def deps_compare_cmd(
    binary: Path,
    root: tuple[tuple[str, Path], ...],
    search_paths: tuple[Path, ...],
    ld_library_path: str,
    exports: ExportSet,
    dry_run: bool,
    verbose: bool,
) -> None:
    """Compare a binary's full dependency stack across two environments.

    Resolves all transitive dependencies in both OLD_ROOT and NEW_ROOT sysroots,
    computes symbol bindings, detects changed DSOs, runs per-library ABI diffs,
    and produces a stack-level compatibility verdict.

    BINARY is the path relative to the sysroot (e.g. usr/bin/myapp).

    \b
    Exit codes:
      0  PASS — binary loads and no harmful ABI changes
      1  WARN — loads but ABI risk detected
      4  FAIL — load failure or binary ABI break
      5  At least one dependency's before/after DSOs were not extracted
         under a comparable profile/scope contract — its
         per-library ABI diff never ran

    \b
    Examples:
      abicheck deps compare usr/bin/myapp --root old=/old-root --root new=/new-root
      abicheck deps compare usr/lib/libfoo.so.1 \\
        --root old=./image-v1 --root new=./image-v2 -o json=-
    """
    from .dry_run import DryRunResult, emit_dry_run

    reject_dry_run_with_exports(dry_run, exports)
    _setup_verbosity(verbose)

    # `/` is the default for both roots, and in a report it reads exactly
    # like an image root someone picked. Track which sides were actually
    # given, rather than comparing the value against `/` (an explicit
    # `--root old=/` is a deliberate choice and must not be labelled a
    # fallback).
    old_root, new_root = Path("/"), Path("/")
    old_root_defaulted = new_root_defaulted = True
    for side, path in root:
        if side in ("old", "both"):
            old_root, old_root_defaulted = path, False
        if side in ("new", "both"):
            new_root, new_root_defaulted = path, False

    # Guard against accidental no-op comparisons.
    if old_root.resolve() == new_root.resolve():
        raise click.UsageError(
            "--root old= and --root new= resolve to the same sysroot; "
            "provide two different roots for stack comparison."
        )

    _reject_missing_search_paths(search_paths, (old_root, new_root))

    # Validate that every existing binary is ELF in both sysroots. Checked
    # ahead of the --dry-run emit below (not just before the real stack walk)
    # -- a stat/magic-byte check is itself cheap, read-only resolution, so a
    # dry run must agree with the real run instead of reporting "ok" for a
    # non-ELF binary the real run immediately rejects (Codex review).
    for _label, side_root in [("old", old_root), ("new", new_root)]:
        resolved = under_sysroot(side_root, binary)
        if resolved.exists():
            fmt_detected = _detect_binary_format(resolved)
            if fmt_detected != "elf":
                raise click.UsageError(
                    f"deps compare requires an ELF binary; got "
                    f"{fmt_detected or 'unknown format'}: {resolved}"
                )

    if dry_run:
        dry_result = DryRunResult(command="deps compare")
        dry_result.add(
            "Inputs",
            f"binary: {binary}",
            f"old-root: {environment_root_label(str(old_root), old_root_defaulted)}",
            f"new-root: {environment_root_label(str(new_root), new_root_defaulted)}",
        )
        dry_result.add(
            "Build/source inputs",
            f"old resolved path: {under_sysroot(old_root, binary)}",
            f"new resolved path: {under_sysroot(new_root, binary)}",
            f"search path: {', '.join(str(p) for p in search_paths)}"
            if search_paths
            else None,
        )
        dry_result.add(
            "Consumer/contract scoping",
            "intended: per-library ABI diff across the resolved dependency stacks",
        )
        dry_result.add(
            "Output and exit-code behavior",
            f"exports: {', '.join(t.spelling or f'{t.fmt}=-' for t in exports.targets)}",
            "exit codes: 0 pass, 1 warn (ABI risk), 4 fail (load/ABI break), "
            "5 not_comparable",
        )
        emit_dry_run(dry_result)

    from .stack_checker import check_stack, exit_decision_for_stack_compare
    from .stack_report import stack_to_json, stack_to_markdown

    try:
        result = check_stack(
            binary,
            baseline_root=old_root,
            candidate_root=new_root,
            ld_library_path=ld_library_path,
            search_paths=list(search_paths) or None,
            baseline_root_defaulted=old_root_defaulted,
            candidate_root_defaulted=new_root_defaulted,
        )
    except SnapshotError as exc:
        # An unreadable DSO export table in either root's closure.
        raise snapshot_click_error(exc) from exc

    def _render(fmt: str) -> str:
        if fmt == "json":
            return stack_to_json(result)
        if fmt == "html":
            from .stack_html import stack_to_html

            return stack_to_html(result)
        return stack_to_markdown(result)

    emit_export_set(exports, _render)

    # ADR-068 D6 / one-comparison-product.md Phase 8: the canonical
    # ExitDecision fold (loadability/abi-risk/not-comparable axes), not the
    # former hand-rolled sys.exit(1)/(4)/(5) chain -- see that function's
    # own docstring for why this reproduces every documented code
    # bit-for-bit, including not_comparable's dominance over fail/warn.
    decision = exit_decision_for_stack_compare(result)
    if decision.code:
        sys.exit(decision.code)
