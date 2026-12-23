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

"""A cohesive slice of ``compare``'s post-comparison phase: scoped gating,
report rendering, suppression-audit attachment, and the set-input flag
rejection shared by the single-pair and directory/package paths.

Split out of :mod:`abicheck.cli_compare_helpers` (2026-09-11, ai-readiness
`file-size` gate) for the usual reason this package exists -- that module
sits at its ``architecture/debt.yaml`` ``no_growth`` baseline (2000 lines),
so a new, cohesive slice belongs in its own file rather than pushing that
one further over the hard cap. ``run_compare`` (and the Click-facing
``compare_preflight``/``compare_result`` modules that now hold its
``_resolve_evaluation_config``/``_attach_use_case_impact``/
``_report_compare_result`` helpers) import these functions back rather than
being moved themselves: two of those three lazily import genuinely
unclassified legacy modules (``compatibility_evaluation_resolver.py``,
``impact/``), which a real *migrated* ``frontends`` package file may not do
(``scripts/check_architecture.py``'s ``unclassified-import`` check applies
only to files physically under a layer's own package path, not to a flat
legacy file merely classified into that layer via ``legacy_paths`` --
``cli_compare_helpers.py`` is the latter). Moving only the callees with no
such dependency, not the call site, keeps every existing
``cli_compare_helpers.<name>`` reference (docstrings, comments) resolving
exactly as before, since Python looks a bare name up in the *calling*
module's globals at call time, not in the module that originally defined it.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import click

from ...cli_compare_fold import (
    _fold_scoped_compat_into_text,
    _fold_suppression_audit_into_text,
    _fold_use_case_impact_into_text,
)
from ...cli_compare_options import (
    _reject_set_input_flags,
)
from ...cli_resolve import (
    _reject_evidence_flags_for_set_inputs,
)
from ...workflows.consumer_scope_gate import (
    UsedByConsumerError,
    UsedByEvidenceError,
    UsedByLibraryError,
    apply_scoped_gating,
)

if TYPE_CHECKING:
    from ...checker_types import DiffResult
    from ...model import AbiSnapshot
    from ...model.consumer_spec import ConsumerAppInput
    from ...workflows.gate import SeverityConfig
    from ...workflows.policy_file import PolicyFile


def _render_output(
    fmt: str,
    result: DiffResult,
    old: AbiSnapshot,
    new: AbiSnapshot | None = None,
    *,
    follow_deps: bool = False,
    show_only: str | None = None,
    report_mode: str = "full",
    show_impact: bool = False,
    severity_config: SeverityConfig | None = None,
    demangle: bool = False,
    contract_evaluation: bool = False,
    require_complete_analysis: bool = False,
) -> str:
    """Render comparison result in the requested output format.

    No ``stat``/``show_recommendation`` parameters: the one-line summary is
    reached only via ``fmt == frontends.render.ONELINE_FORMAT``
    (``-o oneline=...``), and the summary-only JSON via
    ``reporter.to_stat_json``.

    ``show_recommendation=True`` is still passed explicitly below even though
    :func:`~abicheck.frontends.render.render_output`'s own default is now ``True`` as well. It is
    redundant, deliberately: this wrapper states the CLI's own contract (the
    release recommendation is unconditional for every CLI invocation) rather
    than inheriting it, so a future change to the library default cannot alter
    CLI output without a test here failing first. It previously *compensated*
    for a ``False`` default, which is the divergence the defaults-alignment
    pass removed.
    """
    # `frontends.render` directly, not the `service` facade that re-exports
    # it (abicheck/frontends/AGENTS.md).
    from ..render import render_output

    return render_output(
        fmt,
        result,
        old,
        new,
        follow_deps=follow_deps,
        show_only=show_only,
        report_mode=report_mode,
        show_impact=show_impact,
        severity_config=severity_config,
        demangle=demangle,
        contract_evaluation=contract_evaluation,
        show_recommendation=True,
        require_complete_analysis=require_complete_analysis,
    )


def _apply_scoped_gating(
    result: Any,
    old: Any,
    new: Any,
    policy: str,
    pf: PolicyFile | None,
    *,
    used_by_apps: tuple[ConsumerAppInput, ...],
    required_symbols: tuple[str, ...],
    used_by_old_input: Path,
    used_by_new_input: Path,
    severity: Any,
    suppression: Any,
) -> int | None:
    """CLI adapter for :func:`~abicheck.workflows.consumer_scope_gate.apply_scoped_gating`.

    Runs the workflow gate and renders its typed refusals as the click errors
    (and so the exit codes) the ``--used-by`` flags have always produced.
    """
    try:
        return apply_scoped_gating(
            result,
            old,
            new,
            policy,
            pf,
            used_by_apps=used_by_apps,
            required_symbols=required_symbols,
            used_by_old_input=used_by_old_input,
            used_by_new_input=used_by_new_input,
            severity=severity,
            suppression=suppression,
        )
    except UsedByEvidenceError as exc:
        raise click.UsageError(
            f"--used-by requires OLD/NEW to be real library binaries, or "
            f"JSON snapshots carrying binary evidence (a `dump` of a real "
            f"library, not headers-only); {exc.label} ({exc.path}) is neither."
        ) from exc
    except UsedByConsumerError as exc:
        # A REQUIRED consumer that cannot be read is a bad `--used-by` value
        # (exit 64), as a missing path already is: nothing was analysed.
        raise click.UsageError(f"--used-by consumer: {exc.cause}") from exc
    except UsedByLibraryError as exc:
        # The operand itself loaded; only its export table read short. That
        # is an analysis the tool could not finish (exit 1), not a bad value.
        raise click.ClickException(f"--used-by library: {exc.cause}") from exc


def _render_compare_report(
    result: Any,
    old: Any,
    new: Any,
    *,
    fmt: str,
    follow_deps: bool,
    show_only: str | None,
    report_mode: str,
    show_impact: bool,
    severity_config: Any,
    demangle: bool,
    contract_evaluation: bool,
    require_complete_analysis: bool = False,
) -> str:
    """Render one compare report and fold every post-render section into it.

    The primary (``--format``) and secondary (``-o``) renders
    run the identical pipeline and differ only in their arguments, so
    they share this one function rather than keeping two copies that can drift.

    No ``stat``/``recommend`` parameters (CLI cleanup phase two, PR 1): see
    ``_render_output``/``frontends.render.render_output`` for where the
    one-line format and the unconditional recommendation now live.

    ADR-061 Phase 2 item 5: this used to be a four-fold pipeline -- the
    fourth step, ``_fold_evidence_depth_into_json``, re-parsed the JSON text
    this function was about to return to splice in
    ``old_evidence_depth``/``new_evidence_depth``. Both are now resolved
    once by the caller and attached onto ``result`` before this function
    ever runs (see ``checker_types.DiffResult.old_evidence_depth``'s own
    docstring), so ``_render_output``'s own ``to_json`` call already emits
    them and no fourth fold-in is needed here any more.
    """
    text = _render_output(
        fmt,
        result,
        old,
        new,
        follow_deps=follow_deps,
        show_only=show_only,
        report_mode=report_mode,
        show_impact=show_impact,
        severity_config=severity_config,
        demangle=demangle,
        contract_evaluation=contract_evaluation,
        require_complete_analysis=require_complete_analysis,
    )
    text = _fold_scoped_compat_into_text(
        text,
        fmt,
        result,
        severity_config=severity_config,
        show_only=show_only,
        report_mode=report_mode,
        contract_evaluation=contract_evaluation,
        demangle=demangle,
    )
    # Plan slice 7o: unconditional. `result.suppression_audit` is attached
    # whenever suppression was given, and every machine format has always
    # emitted it; the retired `suppressions` view token gated only whether the markdown/
    # text/review render echoed it. ADR-067's record-before-disposing rule
    # says a suppressed finding may not be invisible because a token was
    # not typed, so the fold now runs on the field itself -- a no-op, as
    # before, on a run with no `--suppress`.
    text = _fold_suppression_audit_into_text(
        text,
        fmt,
        result.suppression_audit,
        demangle=demangle,
    )
    return _fold_use_case_impact_into_text(
        text, fmt, result, show_only, demangle=demangle
    )


def _reject_flags_unsupported_for_set_inputs(
    ctx: click.Context,
    *,
    old_input: Path,
    new_input: Path,
    dry_run: bool,
    binding_output: bool,
    used_by_apps: tuple[ConsumerAppInput, ...],
    required_symbols: tuple[str, ...],
    diagnostic_comparison: bool,
    include_labels: dict[Path, str] | None,
    use_cases_manifest: Path | None = None,
    pdb_path: Path | None = None,
) -> tuple[str | None, tuple[Path, ...]]:
    """Reject the single-pair-only flags on a directory/package compare.

    The per-library fan-out (``compare-release`` backend) consumes the
    resolved scheme from config but has no public CLI support for these
    flags on set inputs -- reject them loudly (ADR-037 D12). Validated ahead
    of the ``--dry-run`` emit so a dry run can't report "ok" for a flag
    combination the real run would then reject.

    ``--pack`` is not rejected here: the caller resolves it separately right
    after this call. ``-o`` (``secondary_writes``, repeatable per
    ADR-068 D4/Phase 5) is not rejected either -- the release engine
    supports it directly (at most one write; see ``_dispatch_release_
    compare``'s own rejection of a second one), so it is simply forwarded.

    Returns the ``--depth`` value the caller should forward to the fan-out
    -- any rung of the public ladder, or ``None``. No rung is rejected; a
    shortfall is ADR-064's exit-7 axis, per member (see
    :func:`~abicheck.cli_compare_options._resolve_depth_for_set_inputs`).
    """
    from ...errors import ReleaseOperandUsageError
    from ...workflows.release_consumer import consumer_copies

    deployment_clients = tuple(app for app in used_by_apps if isinstance(app, Path))
    if deployment_clients:
        if not binding_output:
            raise click.UsageError(
                "--used-by on release directories needs JSON or Markdown output"
            )
        if dry_run:
            for app in deployment_clients:
                try:
                    consumer_copies(old_input, new_input, app)
                except ReleaseOperandUsageError as exc:
                    raise click.UsageError(str(exc)) from exc
    _reject_set_input_flags(
        used_by_apps=tuple(app for app in used_by_apps if not isinstance(app, Path)),
        required_symbols=required_symbols,
        use_cases_manifest=use_cases_manifest,
        diagnostic_comparison=diagnostic_comparison,
        include_labels=include_labels,
        pdb_path=pdb_path,
    )
    return _reject_evidence_flags_for_set_inputs(ctx), deployment_clients
