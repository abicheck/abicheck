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

"""Progressive-disclosure ``--help`` grouping (G21.8 / collapse M1 + M2).

The big commands carry dozens of options (``compare`` ~62, ``dump`` ~39); a flat
list is the dominant source of perceived CLI complexity. rich-click renders the
options in named panels so the everyday inputs lead and the long tail
(per-side overrides, debug-info resolution, L3-L5 evidence, …) is grouped rather
than dumped. This is purely presentational — no option is added, removed, or
renamed.

Keys use rich-click's ``fnmatch`` wildcard form (``"* compare"``) so the panels
render regardless of the program name — ``abicheck compare``, ``python -m
abicheck compare``, or the ``main`` prog click uses under test. Unlisted options
fall through to a default panel, and an unmatched command renders ungrouped — so
this can never break a command, only prettify it.

``compare`` and ``dump`` additionally get a second, orthogonal disclosure
axis (M2): plain ``--help`` on each shows only a curated common subset
(:data:`COMPARE_COMMON_OPTION_NAMES` / :data:`DUMP_COMMON_OPTION_NAMES`),
folding the long tail behind ``--help-all``. See :func:`curated_help_options`
(the shared factory) and its two per-command instances,
``compare_help_options``/``dump_help_options``. ``scan`` used to be a third
instance (``scan_help_options``/``SCAN_COMMON_OPTION_NAMES``) until ADR-068
Phase 6 retired the command outright.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from copy import copy
from typing import TypeVar

import click

from .discovery import COMPARE_BRIEF, json_help, pair_exit_help, topic_help

F = TypeVar("F", bound=Callable[..., object])

# Root command panels — group the top-level verbs by role in `abicheck --help`
# rather than one flat list, per the ADR-042/ADR-043 framing: the four
# core-analysis verbs, the report-level `aggregate` fan-in (workflow
# composition over already-produced reports, not a binary analysis), and the
# advanced `project` group. rich-click keys these by the *exact* root command path,
# which differs per entry point (the console script `abicheck`, `python -m
# abicheck`, `python -m abicheck.cli`, and `main` under CliRunner) — a single
# root token, so the `* <cmd>` wildcard the option panels use does not apply.
# Registering the same panels under each keeps grouping consistent across every
# documented invocation. A verb not listed still shows (rich-click falls it back
# into a default panel), so a new command never silently vanishes.
_ROOT_COMMAND_PANELS: list[dict[str, object]] = [
    {"name": "Core analysis", "commands": ["dump", "compare", "deps"]},
    {
        "name": "Workflow composition",
        "commands": ["aggregate"],
    },
    {
        "name": "Project integration (advanced)",
        "commands": ["project"],
    },
]
COMMAND_GROUPS: dict[str, list[dict[str, object]]] = {
    root: _ROOT_COMMAND_PANELS
    for root in ("abicheck", "main", "python -m abicheck", "python -m abicheck.cli")
}

# Per-command option panels. Options not listed here land in rich-click's
# default trailing panel, so a new flag never has to be added here to work.
OPTION_GROUPS: dict[str, list[dict[str, object]]] = {
    "* compare": [
        # Phase 7 (one-comparison-product.md §4.1): --lang and the whole
        # "Toolchain (header parsing)" panel this file used to carry here
        # (--ast-frontend/--compiler/--compiler-prefix/--compiler-option/
        # --sysroot/--nostdinc) are gone from compare's CLI entirely --
        # .abicheck.yml's compile: block is their only source now, so
        # there is nothing left here to group.
        {"name": "Inputs", "options": ["--header", "--include", "--define"]},
        {
            "name": "Output & reporting",
            "options": [
                "--output",
                "--config",
                "--set",
                "--verbose",
            ],
        },
        {
            "name": "Policy & severity",
            "options": [
                "--policy",
                "--suppress",
                "--severity-preset",
            ],
        },
        {
            "name": "Debug info",
            # The format/debuginfod/dwarf-only knobs are config-only now (the
            # `debug:` config block, ADR-040 L2) -- their hidden CLI spellings
            # were removed outright in ADR-068 D5 / Phase 7a; only the coarse
            # per-run override stays a visible flag, and since Phase 7n it is
            # the whole role: --debug-info covers a directory, a detached
            # debug file, and a debug package (--debug-root merged into it,
            # which is also why it left the Release panel below).
            "options": ["--debug-info"],
        },
        {
            "name": "Build & source evidence (--depth build/source)",
            "options": [
                "--build-info",
                "--sources",
                "--depth",
            ],
        },
        {
            "name": "Dependencies",
            "options": ["--follow-deps", "--search-path", "--ld-library-path"],
        },
        {
            "name": "Per-side overrides",
            "options": [
                "--label",
            ],
        },
        # Phase 7n: the "Build-config matrix & idioms" panel is gone --
        # a probe-matrix snapshot is one of --build-info's operands now, so
        # it shows up in the build-evidence panel above with the compile
        # context it may be supplied alongside.
        {
            # Phase 7d (one-comparison-product.md §4.1): --dso-only/
            # --fail-on-removed-library/--include-private-dso/
            # --on-incomplete-scope are gone from this group -- release.
            # dso_only/gate.fail_on_removed_library/release.
            # include_private_dso/scope.on_incomplete in .abicheck.yml are
            # their only source now, no surviving CLI override. --keep-
            # extracted/--no-bundle-analysis are gone too, with no config
            # replacement (ADR-068 D5 -- neither survives its three guards).
            # Phase 7n: --debug-info moved to the "Debug info" panel (it is
            # the whole debug role now) and --devel-pkg is gone -- a devel
            # package is one of -H/--header's transports, so it appears in
            # the Inputs panel with the headers it carries.
            "name": "Release (directory/package inputs)",
            # Plan slice 7m: --output-dir is gone from this panel -- the
            # per-component fan-out is a destination shape inside --output's
            # own export request (`-o json=reports/`), so it is documented
            # where every other export is.
            "options": [
                "--instantiation-manifest",
            ],
        },
    ],
    "* dump": [
        # Phase 7 (one-comparison-product.md §4.2): --lang and the whole
        # "Toolchain" panel this file used to carry here (--ast-frontend/
        # --compiler/--compiler-prefix/--compiler-option/--sysroot/
        # --nostdinc) are gone from dump's CLI entirely -- .abicheck.yml's
        # compile: block is their only source now.
        {
            "name": "Inputs",
            "options": [
                "--header",
                "--include",
                "--define",
                "--label",
            ],
        },
        {"name": "Output", "options": ["--output", "--dry-run", "--verbose"]},
        {
            # Phase 7c: --dwarf-only/--debug-format/--debuginfod/
            # --debuginfod-url/--pdb-path are gone too (debug: config block
            # only); only the coarse per-run --debug-info override stays a
            # visible flag (Phase 7n renamed it from --debug-root), matching
            # compare's own "Debug info" panel.
            "name": "Debug info",
            "options": ["--debug-info"],
        },
        {
            "name": "Build & source evidence (--depth build/source)",
            "options": [
                "--depth",
                "--build-info",
                "--sources",
                "--config",
            ],
        },
        {
            "name": "Dependencies",
            "options": ["--follow-deps", "--search-path", "--ld-library-path"],
        },
        {
            "name": "Provenance",
            "options": ["--provenance"],
        },
    ],
    # The "* scan" panel used to live here; ADR-068 Phase 6 retired the
    # `scan` command outright.
}


def _disable_cross_panel_dedup(groups: dict[str, list[dict[str, object]]]) -> None:
    """Stamp ``deduplicate: False`` onto every panel dict in *groups*.

    rich-click's ``CommandGroupDict``/``OptionGroupDict`` both default
    ``deduplicate`` to ``True``: when the *same* option/command name appears
    in more than one panel, its resolver (``rich_panel._resolve_panels_from_config``)
    calls ``list.remove()`` **on the panel dict's own ``commands``/``options``
    list object** to drop the later duplicate -- not a copy. None of our
    panels intentionally rely on that (each name here is listed in exactly
    one panel), so this is a no-op for rendered output either way -- but
    leaving the default on is a live landmine: every panel list here is a
    module-level literal, built once and reused for every subsequent
    ``--help`` render in the process (`configure_rich_help()` itself only
    runs once, at :mod:`abicheck.cli` import time). Given enough distinct
    root-help renders in one process (any full test session invoking
    ``CliRunner().invoke(main, ["--help"])`` repeatedly, e.g. under
    pytest-xdist), rich-click's resolver eventually perceives a
    (spurious, cross-call) duplicate and permanently deletes entries from
    these panels for the rest of the process -- observed as CI-only,
    order-dependent panel corruption (`Workflow composition`/`Project
    integration` silently vanishing) that never reproduced in an isolated
    run (CI incident, ADR-054 PR review). Disabling dedup entirely removes
    the mutation path, independent of root-causing rich-click's own caching.
    """
    for panels in groups.values():
        for panel in panels:
            panel["deduplicate"] = False


_disable_cross_panel_dedup(COMMAND_GROUPS)
_disable_cross_panel_dedup(OPTION_GROUPS)


def _ensure_utf8_streams() -> None:
    """Reconfigure stdout/stderr to UTF-8 on Windows, where they otherwise are not.

    A `python -m abicheck.cli --help`/error-path write raises ``UnicodeEncodeError``
    and crashes the process when help/error text carries a non-ASCII character
    (an em dash, an arrow, …, both used throughout this CLI's help strings) and
    the stream isn't a real UTF-8-capable console — e.g. redirected/piped output
    on Windows, which defaults to the legacy ANSI code page rather than UTF-8.
    POSIX terminals already default to UTF-8, so this is a no-op there.
    ``reconfigure`` is a no-op if the stream is already UTF-8, and ``errors="replace"``
    is a last-resort safety net rather than a crash if some other exotic case slips
    through.
    """
    if sys.platform != "win32":
        return
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")


def configure_rich_help() -> None:
    """Register the option-group panels with rich-click (idempotent).

    Best-effort: if rich-click is unavailable the CLI still works with click's
    plain help, so the import failure is swallowed rather than aborting startup.
    """
    _ensure_utf8_streams()
    try:
        import rich_click
    except ImportError:  # pragma: no cover - rich-click is a declared dependency
        return
    # rich-click types the values as its OptionGroupDict TypedDict; our plain
    # dict literal is structurally compatible but mypy can't prove it.
    rich_click.rich_click.OPTION_GROUPS.update(OPTION_GROUPS)  # type: ignore[arg-type]
    rich_click.rich_click.COMMAND_GROUPS.update(COMMAND_GROUPS)  # type: ignore[arg-type]
    # Render help monochrome (no ANSI). CI runners set FORCE_COLOR/CI, which
    # would make rich emit colour escapes even into a pipe — env-dependent output
    # that breaks help-substring tests on some platforms but not others. The
    # grouping panels (the actual M1 win) are unaffected; only colour is dropped,
    # so help text is deterministic everywhere.
    rich_click.rich_click.COLOR_SYSTEM = None


# ── `compare --help-all` second-level disclosure (G21.8 / collapse M2) ───────
#
# The panels above (M1) already regroup all ~62 ``compare`` options so the flat
# list isn't the whole story, but a first-time user still sees all ~62 in one
# ``--help`` screen. This is a second axis, orthogonal to panels: a curated
# subset of the everyday options stays on plain ``compare --help``; the long
# tail (per-side toolchain overrides, build-config matrix idioms, release
# knobs, …) is folded behind ``compare --help-all``. Purely presentational —
# every option keeps working unqualified; only its default *visibility* in the
# help screen changes.
#
# Dest names (``click.Option.name``), not flag strings: a few options share
# aliases (``-o``/``--output``) or are repeatable/tuple-valued (``-o``,
# ``output.view``,
# ADR-068 D4/Phase 5's collapse of --report-mode/--show-only/--demangle/
# --no-demangle/--explain-patterns into one dest) where only one dest exists
# either way.
COMPARE_COMMON_OPTION_NAMES: frozenset[str] = frozenset(
    {
        # Inputs
        "header",
        "include",
        # ADR-074's -D/--define: an opt-in public surface that only exists
        # under a feature macro is unreachable without it, so it belongs
        # with -H/-I rather than behind --help-all.
        "defines",
        # --lang has no Click dest here any more (Phase 7: compile.lang
        # config-only, one-comparison-product.md §4.1).
        # Output & reporting -- one dest ("exports") for the whole export
        # request since plan slice 7m; the retired "fmt" was the other half
        # of the pair it replaced.
        "exports",
        # Policy & severity
        "config",
        # --set PATH=VALUE: the config-key spelling of the moved options.
        "config_overrides",
        "policy",
        "suppress",
        "severity_preset",
        # Scoped comparison (ADR-043) — headline feature, not a long-tail knob
        "used_by_apps",
        # Build & source evidence
        "depth",
        "sources",
        "build_info",
        # Contract domain (ADR-049 Phase 6/7) -- headline feature per the CLI
        # audit's proposed clean `compare` surface, and the one flag that asks
        # for a contract decision at all (cli_options.resolve_contract_evaluation).
        "contract_mode",
        # Debug info -- only the coarse per-run override stays visible; the
        # format/debuginfod/dwarf-only knobs are config-only now (the `debug:`
        # config block, ADR-040 L2) -- their hidden CLI spellings were removed
        # outright in ADR-068 D5 / Phase 7a.
        "debug_info",
        # Per-side overrides -- version labelling is routine for bare .so
        # inputs (--pdb-path is gone: debug.pdb_path config only, Phase 7).
        "version",
        # Universal
        "verbose",
        "dry_run",
        # The help options themselves always stay visible
        "help",
        "help_all",
        "help_json",
        "help_topic",
    }
)


_COMPARE_QUICK_START = f"""Compare two ABI surfaces from libraries or saved snapshots.

\b
abicheck compare old/libfoo.so new/libfoo.so \\
  --header old=old/foo.h --header new=new/foo.h -o summary-json=-
abicheck compare baseline.json new/libfoo.so --header new=new/foo.h

Add -o json=report.json for the full report.
A nonzero exit code can still produce valid JSON. Read gate.exit_code
separately from compatibility_verdict. Incomplete contract coverage
contributes exit 1 without changing the verdict.

\b
{pair_exit_help()}

See --help-all for severity settings, audits and more examples.
"""


def _brief_compare_param(param: click.Parameter) -> click.Parameter:
    if not isinstance(param, click.Option):
        return param
    option = copy(param)
    if option.name == "exports":
        # Keep the format list generated by export_options.
        formats, _, _ = (option.help or "").partition("Repeatable:")
        option.help = formats + "Repeat -o for multiple reports."
    elif option.name in COMPARE_BRIEF:
        option.help = COMPARE_BRIEF[option.name]
    return option


def _make_help_callback(
    command_label: str, common_names: frozenset[str]
) -> Callable[[click.Context, click.Parameter, bool], None]:
    """Build the curated ``--help`` callback for one command.

    Factored out of the original ``compare``-only implementation so ``dump``
    (G21.8 follow-on) gets the identical curated/full split without a
    copy-pasted callback per command — the closure just captures which
    command's name to print in the pointer message and which dest-name set
    counts as "common" for it.
    """

    def _help_callback(
        ctx: click.Context, _param: click.Parameter, value: bool
    ) -> None:
        if not value or ctx.resilient_parsing:
            return
        cmd = ctx.command
        original_params = cmd.params
        # Filter the *params list* itself rather than flipping each Option's
        # ``hidden`` flag: rich-click's OPTION_GROUPS panels (M1) resolve their
        # members by name against ``command.get_params(ctx)`` at render time and
        # include them regardless of ``hidden`` — that flag only affects options
        # that fall through to the default catch-all panel, which is nearly none
        # of this command's options once M1 grouped them all. Removing the
        # advanced options from ``params`` for the duration of this render means
        # the named panels simply can't find them, so they resolve to zero rows
        # and rich-click drops the (now-empty) panel entirely. Arguments always
        # stay.
        common = [
            p
            for p in original_params
            if isinstance(p, click.Argument) or p.name in common_names
        ]
        # The footer promises "--help-all shows those N options" -- true only
        # for a folded option that --help-all can actually render. A Click-``hidden``
        # option renders there too *only* if some OPTION_GROUPS panel lists one
        # of its flag strings (same bypass noted above); one that is hidden and
        # unlisted (a deprecated no-op shim like --header-graph) never appears
        # even there (Codex review, PR #757).
        # Counting those in "advanced option(s) hidden" would overstate what
        # --help-all actually recovers, so they're excluded from the count here
        # -- they were never part of this M2 disclosure axis to begin with.
        panel_flags: set[str] = set()
        for panel in OPTION_GROUPS.get(f"* {command_label}", []):
            panel_flags.update(panel.get("options", ()))  # type: ignore[arg-type]
        common_ids = {id(p) for p in common}
        recoverable_via_help_all = [
            p
            for p in original_params
            if id(p) not in common_ids
            and (not getattr(p, "hidden", False) or set(p.opts) & panel_flags)
        ]
        hidden_count = len(recoverable_via_help_all)
        # Render a local view so simultaneous calls and --help-all retain
        # the registered command and its complete option descriptions.
        view = copy(ctx)
        view.command = copy(cmd)
        view.command.params = common
        if command_label == "compare":
            view.command.help = _COMPARE_QUICK_START
            view.command.params = [_brief_compare_param(p) for p in common]
        click.echo(view.get_help(), color=ctx.color)
        click.echo(
            f"\n{hidden_count} advanced option(s) hidden. "
            f"Run 'abicheck {command_label} --help-all' to see those options."
        )
        ctx.exit()

    return _help_callback


def _help_all_callback(
    ctx: click.Context, _param: click.Parameter, value: bool
) -> None:
    if not value or ctx.resilient_parsing:
        return
    click.echo(ctx.get_help(), color=ctx.color)
    ctx.exit()


def curated_help_options(
    command_label: str, common_names: frozenset[str]
) -> Callable[[F], F]:
    """Replace a command's automatic ``--help`` with a curated/full pair.

    ``command_label`` is the command name as typed on the command line (used
    only in the "advanced option(s) hidden" pointer message); ``common_names``
    is the set of dest names (``click.Option.name``, not flag strings) that
    stay visible on plain ``--help`` — everything else folds behind
    ``--help-all``.

    Declaring our own ``--help`` here (rather than adding a *second* option)
    is deliberate: Click only auto-adds its default help option when no
    existing param already claims the ``--help`` flag string, so this one
    decorator both replaces the default (curated) behaviour and adds the new
    ``--help-all`` (full) escape hatch, with no risk of two competing
    ``--help`` options.
    """

    def _decorator(func: F) -> F:
        func = topic_help(json_help(func))
        func = click.option(
            "--help-all",
            is_flag=True,
            default=False,
            expose_value=False,
            is_eager=True,
            callback=_help_all_callback,
            help="Show every option, including advanced/less-common ones.",
        )(func)
        func = click.option(
            "--help",
            is_flag=True,
            default=False,
            expose_value=False,
            is_eager=True,
            callback=_make_help_callback(command_label, common_names),
            help="Show common options and exit. Use --help-all to see the "
            "remaining advanced options.",
        )(func)
        return func

    return _decorator


# ``compare``'s own curated/full pair (the original G21.8 M2 instance).
compare_help_options: Callable[[F], F] = curated_help_options(
    "compare", COMPARE_COMMON_OPTION_NAMES
)


# ── `dump --help-all` (same disclosure, applied to a second big command,
# G21.8 follow-on) ─────────────────────────────────────────────────────────
#
# Dest names, mirroring COMPARE_COMMON_OPTION_NAMES above.
DUMP_COMMON_OPTION_NAMES: frozenset[str] = frozenset(
    {
        # Inputs
        "headers",
        "includes",
        "version",
        # ADR-074's -D/--define -- see the note in COMPARE_COMMON_OPTION_NAMES.
        "defines",
        # Build & source evidence (--depth build/source)
        "depth",
        "sources",
        "build_info",
        "dump_manifest_path",
        # Project config
        "build_config",
        # Debug info -- the coarse per-run override stays visible on `dump`
        # too, same as on `compare` above (whose own dest is `debug_info`,
        # split into sided per-transport destinations by
        # `options/evidence_roles.py`; `dump` binds `--debug-info` straight
        # to the plural `debug_roots` multiple=True parameter -- CodeRabbit
        # review, PR #1146, finding #4: this name was missing here, so plain
        # `dump --help` never showed a real, still-supported flag).
        "debug_roots",
        # Output
        "output",
        "snapshot_compression",
        "dry_run",
        "verbose",
        # The help options themselves always stay visible
        "help",
        "help_all",
        "help_json",
        "help_topic",
    }
)

# SCAN_COMMON_OPTION_NAMES/scan_help_options used to live here (the `scan
# --help`/`scan --help-all` curated/full split); ADR-068 Phase 6 retired the
# `scan` command outright.

dump_help_options: Callable[[F], F] = curated_help_options(
    "dump", DUMP_COMMON_OPTION_NAMES
)
