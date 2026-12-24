# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""One release member's comparison: the per-member compare primitive.

:func:`compare_member` runs one member's already-resolved
:class:`~abicheck.workflows.release_member_request.ReleaseMemberCompareRequest`
through the single Tier-2 chokepoint (``run_compare_request``, ADR-037 D1),
building the member's typed :class:`CompareRequest` directly rather than
through the keyword API, and records the release's resolved rich-tier config
on the result. A directory/package ``compare`` and the typed API therefore
score a member exactly as a single-pair comparison of the same operands does
(ADR-063 "one model, any cardinality"). Operand normalization (following GNU
ld linker scripts, with its user-facing note) stays with the frontend that
owns the terminal.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .compare.execute import run_compare_request
from .release_member_request import ReleaseMemberCompareRequest, member_compare_request

if TYPE_CHECKING:
    from ..checker_types import DiffResult
    from ..policy.exit_decision import ExitDecision
    from ..policy.severity import SeverityConfig
    from .package_layout import PackageContexts
    from .service_requests import CompareResult

__all__ = [
    "compare_member",
    "member_exit_decision",
    "record_release_resolved_config",
    "stamp_member_exit_contributions",
]


def compare_member(
    request: ReleaseMemberCompareRequest,
    pack_application: Any = None,
    *,
    package_contexts: PackageContexts | None = None,
) -> CompareResult:
    """Compare one member's *request* and return its result.

    *request* is the release's parent request with this member's
    :class:`~abicheck.workflows.release_member_request.MemberDelta` applied;
    :func:`member_compare_request` maps every one of its fields onto the
    member's :class:`CompareRequest`, so no setting the release resolved can
    be dropped here. Earlier the member went through the keyword API, which
    re-translated the request into loose keywords and back; each historical
    gap in that forwarding (``include_dependencies``, the contract flags,
    ``--pack``, the compile context, ``--depth``, ``scope.public_header_dirs``,
    ``--exclude-header``, ``lang_explicit``, the deployment matrix) was a
    release member silently disagreeing with the identical single-pair
    comparison.

    *pack_application* is the release's resolved ``--pack`` contribution
    (a ``pack_application.PackApplication``, typed loosely because that module
    is not ADR-061-classified yet); its
    overrides are already on *request*. It is passed separately only for the
    rich-tier config record below.
    """
    pair = member_compare_request(request)
    if package_contexts is not None:
        from dataclasses import replace

        pair = replace(
            pair,
            old=replace(pair.old, compile=package_contexts.old),
            new=replace(pair.new, compile=package_contexts.new),
        )
    result = run_compare_request(pair)
    # The rich-tier config is recorded under exactly the condition the
    # single-pair CLI (`resolve_and_apply`) and the typed API
    # (`install_resolved_gate_receipt`) record one: a contract evaluation, or
    # a pack that contributed. A plain member run stays on the documented
    # baseline tier -- stamping the no-pack application's always-resolved
    # config here made every release member report a different
    # `effective_config_digest` than the identical single-pair `compare`
    # (F2 route parity). A `.abicheck.yml` override still reaches the
    # baseline tier's `policy.overrides`, read off the scoring policy file.
    resolved_config = getattr(pack_application, "resolved_config", None)
    if not request.contract_evaluation and (
        pack_application is None or pack_application.is_empty()
    ):
        resolved_config = None
    record_release_resolved_config(result.diff, resolved_config)
    return result


def record_release_resolved_config(result: Any, config: Any) -> None:
    """``record_resolved_config``'s release-fan-out sibling: the config-merge
    half only, called from :func:`compare_member` once per library (CLI
    cleanup phase two, "PR B" effective-config parity).

    Deliberately narrower than ``record_resolved_config``: this stamps
    *config* onto *result.evaluation_config* unconditionally (so
    ``effective_config_digest``'s rich tier is reachable for a ``--pack``-
    only release run, which never builds a ``PersistedContractContext`` at
    all -- same reasoning as that function's own leading comment) and, when
    *result* does carry one (a release run given ``--contract``), merges
    *config* into it via :func:`~abicheck.contract_context.
    with_resolved_config` -- closing the same "rich tier silently
    unreachable" gap for the ``--pack`` + ``--contract`` combination, which
    ``effective_config_fields`` prefers reading off the context over the
    bare attribute whenever one exists (Codex review, fresh evidence).

    Never calls :func:`~abicheck.contract_context.with_resolved_gate`, unlike
    ``record_resolved_config``: that call needs a resolved gate config
    (exit-code scheme/severity) the release fan-out has no per-library
    equivalent of yet -- ``policy.release_gate_options.apply_release_gate_
    pack``'s own docstring already documents that as a separate, deferred
    "GateOptions unification" slice, not something this function should
    reach for on its own.

    Lives here, in ``workflows`` beside the release's other per-member
    stamping, now that ``contract_context`` is ``workflows``-classified and
    ``contract_evidence`` is a public root surface.

    **Preserves the context's own ``suppressions`` when *config* has none**
    (Codex review, fresh evidence): unlike single-pair `compare`'s
    ``resolve_and_apply`` (which passes the real, already-loaded
    ``SuppressionList`` as ``suppression=`` into ``resolve_cli_config``),
    ``resolve_release_pack_application(_from_ctx)`` only ever passes
    ``suppress_path=`` -- and ``_suppression_source`` returns ``None``
    whenever no already-loaded object is given, path or not. So *config*'s
    own ``suppressions`` is always ``None`` regardless of whether the
    release actually has ``--suppress`` active, while *result*'s own
    ``contract_context`` (built per library by ``service.run_compare``) DID
    resolve the real one. A plain ``with_resolved_config`` merge -- which
    replaces the observed ``resolved_config`` wholesale, preserving only the
    two overlay fields it documents -- would silently drop that real
    suppression digest/rule identities from the persisted receipt. Restoring
    it here (rather than fixing the root cause in ``resolve_release_pack_
    application``, which would mean threading an already-loaded
    ``SuppressionList`` through the release CLI's own preflight, before this
    function's caller even exists) keeps the fix local to the one place this
    PR already owns.
    """
    if config is None:
        return

    from ..contract_evidence import PersistedContractContext

    ctx = getattr(result, "contract_context", None)
    if isinstance(ctx, PersistedContractContext):
        from dataclasses import replace

        from ..compatibility_evaluation_frontend import SUPPRESSIONS_FIELD
        from ..contract_context import with_resolved_config

        observed_config = ctx.evaluation_context.resolved_config
        if config.suppressions is None and observed_config.suppressions is not None:
            provenance = dict(config.provenance)
            observed_provenance = observed_config.provenance.get(SUPPRESSIONS_FIELD)
            if observed_provenance is not None:
                provenance[SUPPRESSIONS_FIELD] = observed_provenance
            else:
                provenance.pop(SUPPRESSIONS_FIELD, None)
            config = replace(
                config,
                suppressions=observed_config.suppressions,
                provenance=provenance,
            )
        result.contract_context = with_resolved_config(ctx, config)

    # Stamped last, from the (possibly suppression-restored) *config* above --
    # never the pre-restoration object -- so a Python API consumer reading
    # DiffResult.evaluation_config directly sees the same resolved
    # suppressions as the one merged into contract_context, rather than two
    # disagreeing "resolved" configs on the same result (Codex review, fresh
    # evidence).
    result.evaluation_config = config


def unused_rule_keys_for_release(result: Any) -> dict[str, object]:
    """ADR-067 P1: what a release fold needs to decide "unused in every member".

    The member's effective ``unused_rules`` mode (a release folds to the
    strictest one) and, under ``block`` only, the rule-key lists the fold
    reads. A run that never opted in (mode ``allow``) gains no JSON keys.
    """
    from ..policy.disposition_close import ledger_for
    from ..policy.disposition_rules import configured_rule_rows
    from ..policy.rule_inventory import STATUS_NOT_EVALUATED, STATUS_UNUSED
    from ..policy.unused_rules_gate import resolve_unused_rules_mode

    mode = resolve_unused_rules_mode(result)
    stamped: dict[str, object] = {}
    if mode != "allow":
        stamped["unused_rules_mode"] = mode
    if mode == "block":
        rows = configured_rule_rows(result, ledger=ledger_for(result))
        stamped["configured_rule_keys"] = [row.ref.key() for row in rows]
        # A member that could evaluate a rule (any status but not_evaluated).
        stamped["evaluable_rule_keys"] = [
            row.ref.key() for row in rows if row.status != STATUS_NOT_EVALUATED
        ]
        stamped["unused_rule_keys"] = [
            row.ref.key() for row in rows if row.status == STATUS_UNUSED
        ]
    return stamped


def member_exit_decision(
    result: DiffResult,
    severity_config: SeverityConfig | None,
    require_complete_analysis: bool,
) -> ExitDecision:
    """A release member's exit decision, from the gate derivation and the
    resolver a single-pair ``compare`` of the same pair uses, so a release
    folds what that compare would decide instead of re-deriving each axis
    (ADR-064).

    The plain resolver, not the abort-axes one: the release folds the
    evidence-contract axis separately (``evidence_contract_error_contribution``,
    :func:`stamp_member_exit_contributions`).
    """
    from ..policy.exit_decision import resolve_compare_exit_decision
    from .gate import effective_gate_for_compare

    return resolve_compare_exit_decision(
        result,
        effective_gate_for_compare(
            severity_config,
            require_complete_analysis=require_complete_analysis,
            result=result,
        ),
    )


def stamp_compatibility_contribution(
    entry: dict[str, object], result: DiffResult, decision: ExitDecision
) -> None:
    """Record what *result*'s findings contribute to the release's exit.

    ``compatibility_exit_contribution`` is written only for a member that
    accepted a break (ADR-067 ``breaks: accept``), the one case where the
    member's ``verdict`` no longer states its contribution. It is persisted,
    because the release's legacy exit is resolved after the private keys are
    stripped.
    """
    from ..policy.acknowledgment_breaks import accepted_break_ids

    entry["_compatibility_contribution"] = decision.compatibility_contribution
    if accepted_break_ids(result):
        entry["compatibility_exit_contribution"] = decision.compatibility_contribution


def stamp_member_exit_contributions(
    entry: dict[str, object],
    result: DiffResult,
    severity_config: SeverityConfig | None,
    *,
    require_complete_analysis: bool,
    contract_evaluation: bool,
) -> None:
    """Record every exit axis *result* contributes to its release's fold.

    The compatibility contribution rides the private
    ``_compatibility_contribution`` key (stripped before serialisation) into
    the release's severity fold. The other stamps are persisted report
    fields:

    - the evidence-contract axis (exit 7, recorded rather than raised by
      ``classify_compare_pair``);
    - ``assurance.require_complete`` (ADR-071), via ``stamp_member_assurance``;
    - ADR-067 D6's additions-review floor;
    - ADR-049 Phase 7's contract-coverage floor, under ``--contract`` only.

    Each is ``0`` whenever the run did not ask the question, so library count
    never changes what a setting means.
    """
    from ..policy.exit_decision_precedence import EXIT_EVIDENCE_CONTRACT_ERROR

    decision = member_exit_decision(result, severity_config, require_complete_analysis)
    stamp_compatibility_contribution(entry, result, decision)
    entry["evidence_contract_error_contribution"] = (
        EXIT_EVIDENCE_CONTRACT_ERROR if result.evidence_contract_error else 0
    )
    # `assurance.require_complete` (ADR-071): recorded unconditionally so the
    # per-member status is readable even on a run that did not opt in.
    from .release_assurance_members import stamp_member_assurance

    stamp_member_assurance(entry, result, require_complete=require_complete_analysis)
    entry["additions_review_exit_contribution"] = decision.additions_review_contribution
    # ADR-067 P1: per-member rule keys, so the release fold can decide "unused
    # in every comparison" without re-reading each member's ledger.
    entry["unused_rules_exit_contribution"] = decision.unused_rules_contribution
    # ADR-090: the member's UNCONFIRMED floor, and the block that explains it.
    entry["unconfirmed_exit_contribution"] = decision.unconfirmed_contribution
    from ..policy.unconfirmed_compatibility import unconfirmed_block

    if (unconfirmed := unconfirmed_block(result)) is not None:
        entry["unconfirmed"] = unconfirmed
    entry.update(unused_rule_keys_for_release(result))
    if contract_evaluation:
        entry["contract_coverage_exit_contribution"] = (
            decision.contract_coverage_contribution
        )
        if (unresolved := contract_unresolved_block(result)) is not None:
            entry["contract_unresolved"] = unresolved


def contract_unresolved_block(result: Any) -> dict[str, object] | None:
    """``contract.unresolved``'s resolved value and the layer that set it.

    ``{"value": "warn", "source": {...}}``: ``source`` is the same field
    provenance a scalar report's ``contract_context.evaluation_context.
    field_provenance`` carries (``layer``, ``path``, ``sha256``,
    ``selected_by``), so a reader can tell a ``--config`` file from a
    ``kind: contract`` pack or the built-in default. ``None`` when the
    member carries no resolved configuration.
    """
    config = getattr(result, "evaluation_config", None)
    if config is None or not getattr(config, "provenance", None):
        return None
    provenance = config.provenance
    from ..compatibility_evaluation_frontend import CONTRACT_UNRESOLVED_FIELD
    from ..contract_context_io import _provenance_to_dict as provenance_to_dict

    prov = provenance.get(CONTRACT_UNRESOLVED_FIELD)
    if prov is None:
        return None
    return {"value": config.contract.unresolved, "source": provenance_to_dict(prov)}
