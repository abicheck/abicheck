# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""Cross-source hygiene checks, stated as OLD -> NEW evolution.

ADR-068 D3 / ``docs/contribute/plans/one-comparison-product.md`` P2 and §3
row 3: :mod:`abicheck.buildsource.cross_source_checks` diffs one snapshot's evidence
sources against each other -- it carries no baseline of its own. Before this
module existed it ran only from ``scan_engine.py`` (since retired) against the candidate
binary alone, unreachable from ``compare()``; this module moves that class
of check onto ``compare()``'s own pipeline: it runs a check independently on
OLD and NEW and folds the two one-sided results into a single,
evolution-stated finding set (:class:`~abicheck.checker_policy.
CrossSourceEvolution`). ``checker.compare()`` runs it automatically, on
every invocation -- see its own ``cross_source_checks`` keyword (default
True) -- because ADR-068 D4/D5 classify "a flag that merely enables useful
analysis" as REMOVE: the stage is evidence-gated per check, per side, not
opt-in.

**Scope: all eleven checks, fully migrated.** ``unversioned_exported_symbol``
(``buildsource.cross_source_checks.CHECK_UNVERSIONED_EXPORTED_SYMBOL`` -- chosen first
because it needs no public/internal boundary evidence; only the ELF export
table + version-definition section already present in every ELF
``AbiSnapshot``) and ``private_header_leak`` (``CHECK_PRIVATE_HEADER_LEAK``)
landed first. A second slice added the four checks plan §5 P4 named as
blocked on a public/internal boundary: ``exported_not_public``,
``public_not_exported``, ``rtti_for_internal_type``, and
``public_to_internal_dependency`` (plan §3 rows 3-5). P4 itself -- deriving
that boundary for `compare()` with no new CLI flag -- was solved *upstream*
of this module, not here: every check below still gates on the check-local
evidence signal already baked onto each snapshot (``crosscheck.
_origin_resolvable``/an attached L4/L5 fact), unchanged. What that slice
added was *how a `compare()`-produced snapshot gets a resolvable origin at
all* without ``scan --public-header-dir``: a ``-H``/``--header`` *directory*
argument already fed ``provenance.apply_provenance`` before that PR
(unchanged -- ``workflows.compare.resolve._public_header_sets`` already
splits ``-H`` into files/directories via ``header_utils.
split_public_header_inputs`` and folds any directory into the provenance
set; note this is a pre-existing, narrower rule than ``scan
--public-header-dir``'s own ``workflows.scan_config.public_provenance_set``
-- a lone ``-H`` *file* with no directory still opts ``compare`` into
classification today, unlike ``scan``, and that PR left that
`compare`-specific behavior exactly as it found it rather than
retroactively tightening it), plus a second source, a project's
``.abicheck.yml`` ``scope.public_header_dirs`` list (``buildsource.
build_config.BuildConfig.public_header_dirs``), threaded through
``cli_compare_helpers.run_compare`` -> ``cli_resolve.
_resolve_compare_snapshots``'s ``config_public_header_dirs`` parameter into
the same ``InputSpec.public_header_dirs`` / ``apply_provenance`` machinery a
``-H`` directory already reaches -- one shared boundary primitive, fed from
two input sources; a config entry is always a directory, so it can never
weaken the directory-vs-file asymmetry the retired ``scan --public-header-dir``
implemented verbatim via ``cli_scan_baseline._public_provenance_set``
(``workflows.scan_config.public_provenance_set``). With neither source
present, every declaration stays ``ScopeOrigin.UNKNOWN`` exactly as before,
and each of those four checks evidence-gates to ``NOT_EVALUATED`` per side
rather than fabricating a finding -- the checks themselves needed no change
for this, since they already gated on the same per-snapshot signal
``private_header_leak`` does.

This slice adds the remaining five checks (plan §3 #3's last row): ``header_
build_context_mismatch`` and ``odr_type_variant`` (need only an attached L3
build-evidence / L4 source-ABI-surface fact, no public/internal boundary at
all), ``identity_collision_detected`` (an L4 surface fact), and the two
evidence-*coherence* checks ``compile_context_conflict`` and ``source_
surface_dso_mismatch`` (an L3/L4 fact respectively). None of the five needed
any P4-shaped boundary-derivation work: each already gates on evidence a
`compare()`-produced snapshot can carry today (an embedded ``build_source``
pack with build evidence / a source-ABI surface), the same way ``odr_type_
variant``'s sibling checks above gate on header provenance. With every row
of plan §3 #3 closed, this module's own extension point (below) is done for
now -- a future new cross-source check registers here the same way, but
there is no more backlog to work through.

**Checks an enclosing comparison has taken over are skipped.** The set run
here is :data:`CROSS_SOURCE_EVOLUTION_CHECKS` minus whatever
``crosscheck_ownership.release_owned_checks()`` reports -- empty outside a
release fan-out, so every single-pair ``compare``, ``appcompat`` and
typed-API call is unchanged. A release comparison declares
``public_not_exported`` release-owned for the duration of its member pass,
because that check's *answer* depends on the whole product's exports: a
declaration this member does not export may be exported by a sibling, so
answering it per member against the complete product header surface is a
Cartesian product (787,833 findings on a 28-library Intel MKL release). It
is then answered once, at release level, against the union of the bundle's
exports -- moved, never disabled. See
:mod:`abicheck.workflows.crosscheck_ownership` for the mechanism and why it
is run-scoped rather than a parameter.

**Per-check identity, not a bare ``Change.symbol`` key.** A first version of
this module keyed every check's OLD/NEW pairing on ``symbol`` alone, on the
premise that "the folding logic is check-agnostic, keyed only by symbol, so
long as the check's own findings carry a stable per-side identity in
``symbol``". That premise does not hold for every check:
``private_header_leak`` can legitimately emit *more than one* finding for
the same ``symbol`` -- one public function referencing two distinct
private-header types produces two ``Change`` objects sharing one ``symbol``
but differing ``new_value`` (the leaked type name) -- so a bare
symbol-keyed dict silently collapsed one of the two onto the other.
``public_to_internal_dependency`` has the identical shape: one public
declaration (``Change.symbol``) can depend on more than one distinct
internal entity (``Change.new_value``), each its own finding. Identity is
therefore a **per-check** function (:data:`_IDENTITY_FUNCS`, keyed by check
name), defaulting to plain ``symbol`` for a check that genuinely never emits
more than one finding per symbol:

- ``unversioned_exported_symbol`` -- a given exported symbol either has a
  version or it doesn't, one finding.
- ``exported_not_public`` -- one finding per undocumented *exported symbol
  name* (``Change.symbol`` is the export itself, iterated once per name).
- ``public_not_exported`` -- one finding per *declaration* lacking its
  export (``Change.symbol`` is that declaration's own mangled name/symbol,
  which cannot repeat).

``rtti_for_internal_type`` also emits at most one finding per RTTI symbol
(``Change.symbol``, e.g. ``_ZTI6Widget``) within a single run -- the check's
own ``seen``/``next(...)`` short-circuit keeps exactly one canonical private
type per symbol -- so a bare-``symbol`` identity never collapses two
same-run findings the way ``private_header_leak``'s does. It still registers
its own ``(symbol, new_value)`` identity below rather than relying on the
default, though: unlike the three checks above, the same RTTI symbol name
can plausibly resolve to a *different* private type across OLD and NEW (a
type moved/renamed under an unchanged mangled RTTI name), and a bare-symbol
identity would silently read that as one continuous ``PERSISTENT`` finding
instead of the true resolved-old-type/introduced-new-type pair --
mirroring ``private_header_leak``'s own reasoning even though the
within-one-run collision it specifically guards against cannot happen here.

The five checks this module's second slice adds need the identical
treatment applied per-check, not a single shared rule:

- ``header_build_context_mismatch`` and ``source_surface_dso_mismatch`` --
  default identity is correct. Each emits **at most one** finding per
  snapshot (a single aggregate finding over every ABI-relevant build flag,
  and a single "surface maps to none of this binary's exports" finding
  respectively), so ``symbol`` alone (``""``/the surface's own library name)
  can never collide within one run.
- ``odr_type_variant`` -- one finding per recorded L4 ``odr_conflicts``
  entry, keyed on ``Change.symbol`` (the conflicting type's qualified name)
  alone. But the same type name can carry more than one recorded conflict
  when it is declared/defined across more than one header (each entry names
  its own ``header``, stamped onto ``Change.source_location``) -- a bare
  ``symbol`` identity would collapse two genuinely distinct per-header
  conflicts sharing one type name onto a single OLD/NEW pairing. Registers
  ``(symbol, source_location)``.
- ``identity_collision_detected`` -- one finding per recorded L4 ``identity_
  collisions`` entry, keyed on ``Change.symbol`` (the colliding declaration's
  qualified name). The same qualified name can plausibly collide onto more
  than one distinct identity key across separate USR pairs (``Change.
  new_value``) -- same shape as ``private_header_leak``'s own motivating
  case. Registers ``(symbol, new_value)``.
- ``compile_context_conflict`` -- one finding per conflicting ABI-flag family
  *or* per conflicting `#define` value, all keyed on ``Change.symbol`` (the
  build target's own label). A single build target can carry **more than
  one** conflict at once (e.g. disagreeing on both ``-frtti``/``-fno-rtti``
  *and* a `#define` value) -- these are two independent findings sharing one
  target label, the identical "more than one finding per symbol" shape
  ``private_header_leak``/``public_to_internal_dependency`` already
  motivated. ``new_value`` alone is not enough to disambiguate here (a flag
  conflict's ``new_value`` is the negative flag spelling, a define
  conflict's is the joined value list -- either could in principle collide
  with the other), so this check registers the fuller ``(symbol, old_value,
  new_value)``.

A check whose own identity needs more than ``symbol`` registers its own
identity function here rather than inventing a second folding algorithm.

Authority is unchanged (ADR-028 D3 / ADR-035 D1): every ``Change`` this
module returns keeps whatever ``ChangeKind`` default verdict already
governs it (``RISK``, for all six migrated checks) -- this module never sets
``effective_verdict`` and never invents a new verdict for the
``not_evaluated``/``introduced``/``resolved``/``persistent`` axis. That axis
is purely descriptive.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable

from ..buildsource.cross_source_checks import (
    CHECK_COMPILE_CONTEXT_CONFLICT,
    CHECK_EXPORTED_NOT_PUBLIC,
    CHECK_HEADER_BUILD_CONTEXT_MISMATCH,
    CHECK_IDENTITY_COLLISION,
    CHECK_ODR_TYPE_VARIANT,
    CHECK_PRIVATE_HEADER_LEAK,
    CHECK_PUBLIC_NOT_EXPORTED,
    CHECK_PUBLIC_TO_INTERNAL_DEPENDENCY,
    CHECK_RTTI_FOR_INTERNAL_TYPE,
    CHECK_SOURCE_SURFACE_DSO_MISMATCH,
    CHECK_UNVERSIONED_EXPORTED_SYMBOL,
    CrosscheckConfig,
    run_crosschecks,
)
from ..buildsource.unversioned_base_exports import introduced_base_bound_exports
from ..model import AbiSnapshot
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.evidence_status import Confidence, CrossSourceEvolution
from .crosscheck_ownership import member_owned_checks


def _default_identity(change: Change) -> Hashable:
    """The default per-finding identity: ``Change.symbol`` alone.

    Correct for a check whose own contract guarantees at most one finding
    per symbol (``unversioned_exported_symbol``: a given exported symbol
    either lacks a version or it doesn't). A check without that guarantee
    must register its own identity function in :data:`_IDENTITY_FUNCS`
    instead of relying on this default.
    """
    return change.symbol


#: Per-check identity override for a check whose findings are not uniquely
#: keyed by ``symbol`` alone. ``private_header_leak`` can emit more than one
#: finding for the same symbol (one function leaking two distinct private
#: types), distinguished only by ``new_value`` (the leaked type name) -- see
#: the module docstring's "Per-check identity" note.
_IDENTITY_FUNCS: dict[str, Callable[[Change], Hashable]] = {
    CHECK_PRIVATE_HEADER_LEAK: lambda c: (c.symbol, c.new_value),
    CHECK_PUBLIC_TO_INTERNAL_DEPENDENCY: lambda c: (c.symbol, c.new_value),
    CHECK_RTTI_FOR_INTERNAL_TYPE: lambda c: (c.symbol, c.new_value),
    CHECK_ODR_TYPE_VARIANT: lambda c: (c.symbol, c.source_location),
    CHECK_IDENTITY_COLLISION: lambda c: (c.symbol, c.new_value),
    CHECK_COMPILE_CONTEXT_CONFLICT: lambda c: (c.symbol, c.old_value, c.new_value),
}

#: Checks this module knows how to fold into an evolution-stated finding
#: set. Extending this set to migrate another §3 row means: register the
#: check here, and register its own identity function in
#: :data:`_IDENTITY_FUNCS` above *unless* it shares
#: ``unversioned_exported_symbol``'s "at most one finding per symbol"
#: guarantee (see the module docstring's "Per-check identity" note) --
#: nothing else in this module's folding logic changes. All eleven
#: ``crosscheck.ALL_CHECKS`` entries are registered here now (plan §3 #3).
CROSS_SOURCE_EVOLUTION_CHECKS: frozenset[str] = frozenset(
    {
        CHECK_UNVERSIONED_EXPORTED_SYMBOL,
        CHECK_PRIVATE_HEADER_LEAK,
        CHECK_EXPORTED_NOT_PUBLIC,
        CHECK_PUBLIC_NOT_EXPORTED,
        CHECK_RTTI_FOR_INTERNAL_TYPE,
        CHECK_PUBLIC_TO_INTERNAL_DEPENDENCY,
        CHECK_HEADER_BUILD_CONTEXT_MISMATCH,
        CHECK_ODR_TYPE_VARIANT,
        CHECK_IDENTITY_COLLISION,
        CHECK_COMPILE_CONTEXT_CONFLICT,
        CHECK_SOURCE_SURFACE_DSO_MISMATCH,
    }
)


def _run_one_side(
    snapshot: AbiSnapshot, check: str
) -> tuple[bool, dict[Hashable, Change]]:
    """Run *check* alone against one snapshot.

    Returns ``(evaluated, findings_by_identity)``. ``evaluated`` is True iff
    the check actually ran against this snapshot's evidence *and* saw every
    finding, not just some of them: ``run_crosschecks`` records a
    ``providers`` entry once a check's own status is ``"present"`` even when
    its own ``coverage`` row is later downgraded to ``"partial"`` (its
    ``max_per_check`` cap truncated the finding list) -- a check that
    returned ``"skipped"`` outright (e.g. no ELF symbol table at all, or no
    header/origin provenance) leaves no ``providers`` entry either way.
    Trusting ``providers`` alone would read a capped side as fully
    evaluated, letting a finding beyond the cap misclassify as
    ``INTRODUCED``/``RESOLVED`` instead of the correct ``NOT_EVALUATED``
    (Codex review). ``max_per_check=0`` disables the cap outright for this
    workflow instead of reading the coverage row, since a single migrated
    check's own finding count is not the unbounded, whole-snapshot volume
    the cap exists to bound. ``enabled=frozenset({check})`` restricts this
    call to just *check* -- every other check is recorded as a disabled
    coverage row and never runs, keeping a per-check call cheap.
    ``findings_by_identity`` is empty when the check ran and found nothing
    to flag -- that is a real, evaluated "clean" result, not the same as
    not having run at all.
    """
    cfg = CrosscheckConfig(enabled=frozenset({check}), max_per_check=0)
    result = run_crosschecks(snapshot, cfg)
    evaluated = check in result.providers
    identity = _IDENTITY_FUNCS.get(check, _default_identity)
    providers = tuple(result.providers.get(check, ()))
    by_identity = {}
    for c in result.findings:
        # Which evidence corroborated the finding travels with it, so a
        # report can state it (Change.cross_source_providers).
        if providers and c.cross_source_providers is None:
            c.cross_source_providers = providers
        by_identity[identity(c)] = c
    return evaluated, by_identity


def cross_source_findings(
    old: AbiSnapshot | None, new: AbiSnapshot, changes: list[Change]
) -> list[Change]:
    """Every cross-source finding for this comparison, with the existence
    findings already in *changes* worded from the same accounting.

    The one entry point ``checker.compare()`` calls. Both halves read
    ``buildsource.export_account_decision`` -- the ``exported_not_public``
    check per side, then :func:`~abicheck.workflows.export_existence_wording.
    describe_export_existence` for the ``*_elf_only`` findings the detectors
    produced -- inside one accounting scope, so each snapshot's public
    headers are read and scanned once, and the two findings about one
    export state one answer.
    """
    from ..buildsource.export_account_decision import accounting_scope
    from ..policy.admitted_templates import admitted_template_scope
    from .export_existence_wording import describe_export_existence

    with accounting_scope(), admitted_template_scope():
        if old is None:
            return compute_candidate_cross_source_findings(new)
        found = compute_cross_source_evolution(old, new)
        describe_export_existence(changes, old, new)
    _grade_lost_bodies(changes, found)
    return found


def _grade_lost_bodies(changes: list[Change], found: list[Change]) -> None:
    """A function that was inline and has neither a body nor an export now.

    The old header gave every caller the body, so no other library had to
    provide the function, and a rebuilt caller does not link. The cross-source
    finding keeps its own verdict: it says that this binary lacks the export. A
    release comparison answers that for all its members, and then no finding here
    raises anything."""
    missing = {
        c.symbol
        for c in found
        if c.kind is ChangeKind.PUBLIC_NOT_EXPORTED
        and c.cross_source_evolution is CrossSourceEvolution.INTRODUCED
        and c.confidence is Confidence.HIGH
    }
    for change in changes:
        if change.kind is ChangeKind.FUNC_LOST_INLINE and change.symbol in missing:
            change.effective_verdict = Verdict.API_BREAK
            change.modulation_rule = "func_lost_inline.no_definition"
            change.modulation_reason = (
                "The header no longer defines the function and the library does "
                "not export it: a rebuilt caller does not link."
            )


def compute_candidate_cross_source_findings(new: AbiSnapshot) -> list[Change]:
    """Run every migrated cross-source check against *new* alone.

    The no-baseline counterpart of :func:`compute_cross_source_evolution`
    (``compare --no-baseline``, ADR-068 D2/D3): the candidate is the only
    snapshot that exists, so each check is run once, against real
    candidate-side evidence, and every finding it produces is a
    full-confidence observation about *this build*.

    Every finding is stamped :attr:`~abicheck.model.evidence_status.
    CrossSourceEvolution.NOT_EVALUATED`, unconditionally. That is the whole
    point of this function existing rather than
    ``compute_cross_source_evolution(new, new)``: the two axes an audit must
    keep apart are *confidence in the observation* (high -- the check ran
    against the candidate's own evidence and said so) and *ability to
    establish history* (none -- there is no prior surface to have been
    present or absent in). A self-compare conflates them, answering
    ``PERSISTENT`` -- "present on both sides" -- about a baseline nobody
    supplied and nobody observed, which is a manufactured claim of exactly
    the shape ``vision.md`` forbids. ``NOT_EVALUATED`` is the same state
    this module already assigns whenever one side's evidence cannot
    confirm or deny a finding; a *declared-absent* side is the limiting
    case of that, not a different vocabulary.

    An unevaluated check contributes nothing, the same way it does in the
    two-sided fold: a check whose evidence gate closed leaves no findings,
    and "not run" is recorded as an absent finding rather than a clean one.
    A check an enclosing comparison owns is not run here at all -- see the
    module docstring's "Checks an enclosing comparison has taken over".
    """
    results: list[Change] = []
    for check in sorted(member_owned_checks(CROSS_SOURCE_EVOLUTION_CHECKS)):
        evaluated, findings = _run_one_side(new, check)
        if not evaluated:
            continue
        for key in sorted(findings, key=repr):
            change = findings[key]
            change.cross_source_evolution = CrossSourceEvolution.NOT_EVALUATED
            results.append(change)
    return results


def compute_cross_source_evolution(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Run every migrated cross-source check on *old* and *new* independently
    and return one evolution-stated :class:`Change` per distinct identity
    either side flagged, for each check in :data:`CROSS_SOURCE_EVOLUTION_CHECKS`.

    Each check is run, and its OLD/NEW findings paired, entirely on its own
    (own :func:`_run_one_side` calls, own identity function) -- a finding
    from one check can never be paired against, or share an identity
    bucket with, a finding from a different check, even if their identity
    tuples happen to collide (e.g. the same ``symbol``).

    Per-identity resolution (ADR-068 D3's four states):

    - Evaluated on both sides, flagged on both -> ``PERSISTENT`` (NEW's
      ``Change``, since that is the currently-live finding).
    - Evaluated on both sides, flagged only on NEW -> ``INTRODUCED``.
    - Evaluated on both sides, flagged only on OLD -> ``RESOLVED`` (OLD's
      ``Change`` -- NEW carries no finding to report, but the fact that OLD
      *had* one and NEW does not is itself worth surfacing, per plan
      acceptance criterion F-9: "visible on a passing run").
    - Flagged on a side whose sibling side was **not** evaluated ->
      ``NOT_EVALUATED``, regardless of which side is missing evidence. This
      is the correctness crux (plan §5 P2): a hygiene problem present on
      both real releases must never read as ``INTRODUCED`` merely because
      one side (commonly a stripped/ELF-only baseline) lacked the evidence
      to confirm or deny it.

    An identity flagged on neither side never appears here at all -- there
    is nothing to report and no evolution to state. A check an enclosing
    comparison owns is not run here at all -- see the module docstring's
    "Checks an enclosing comparison has taken over".
    """
    results: list[Change] = []
    for check in sorted(member_owned_checks(CROSS_SOURCE_EVOLUTION_CHECKS)):
        old_evaluated, old_findings = _run_one_side(old, check)
        new_evaluated, new_findings = _run_one_side(new, check)
        if (
            check == CHECK_UNVERSIONED_EXPORTED_SYMBOL
            and old_evaluated
            and new_evaluated
        ):
            # The two-sided half: a base-bound export new in this release
            # (buildsource/unversioned_base_exports). Absent on an evaluated
            # OLD, so the loop below reads it INTRODUCED.
            identity = _IDENTITY_FUNCS.get(check, _default_identity)
            for found in introduced_base_bound_exports(old, new):
                new_findings.setdefault(identity(found), found)

        for key in sorted(set(old_findings) | set(new_findings), key=repr):
            old_hit = key in old_findings
            new_hit = key in new_findings
            if old_evaluated and new_evaluated:
                if old_hit and new_hit:
                    evolution = CrossSourceEvolution.PERSISTENT
                    change = new_findings[key]
                elif new_hit:
                    evolution = CrossSourceEvolution.INTRODUCED
                    change = new_findings[key]
                else:
                    evolution = CrossSourceEvolution.RESOLVED
                    change = old_findings[key]
            elif new_hit and not old_evaluated:
                # NEW flags it; OLD's evidence could not confirm or deny it
                # was already present -- never claim INTRODUCED on that basis.
                evolution = CrossSourceEvolution.NOT_EVALUATED
                change = new_findings[key]
            elif old_hit and not new_evaluated:
                # Symmetric case: OLD flagged it; NEW's evidence could not
                # confirm or deny whether it persists or was resolved.
                evolution = CrossSourceEvolution.NOT_EVALUATED
                change = old_findings[key]
            else:
                # Neither evaluated side flagged this identity -- unreachable
                # in practice (an identity only enters the union when some
                # evaluated side flagged it), kept as a defensive no-op
                # rather than an assertion so a future check reuse can't
                # turn this into a hard crash on an evidence shape this
                # module hasn't seen yet.
                continue
            change.cross_source_evolution = evolution
            results.append(change)
    return results
