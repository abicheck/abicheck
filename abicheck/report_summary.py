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

"""Canonical summary metric computation for all report formats."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .checker import _BREAKING_KINDS, DiffResult
from .model.change_catalog.kinds import HasKind
from .policy.evaluate import effective_kind_sets, evaluated_changes, verdict_for
from .report.change_inventory import ChangeInventorySplit, compute_change_inventory

if TYPE_CHECKING:
    from .model.change import Change
    from .policy.severity import KindSets
    from .report.finding import ReportFinding

# Re-exported under its historical name; the implementation (and the prefix
# tables it relies on) now lives in the canonical name_classification module.
# Listed in __all__ so the re-export is explicit (not an implicit re-export).
from .model.symbol_ownership import symbol_origin as classify_symbol_origin

__all__ = [
    "classify_symbol_origin",
    "ChangeInventorySplit",
    "SurfaceBreakdown",
    "surface_breakdown",
    "ReportSummary",
    "CompatibilityMetrics",
    "compatibility_metrics",
    "build_summary",
]


@dataclass(frozen=True)
class SurfaceBreakdown:
    """Split of a change set by symbol origin (see ``classify_symbol_origin``)."""

    total: int
    rtti: int
    internal: int
    public: int


def surface_breakdown(changes: Sequence[HasKind]) -> SurfaceBreakdown:
    """Classify *changes* by the origin of their symbol."""
    rtti = internal = public = 0
    for c in changes:
        origin = classify_symbol_origin(getattr(c, "symbol", "") or "")
        if origin == "rtti":
            rtti += 1
        elif origin == "internal":
            internal += 1
        else:
            public += 1
    return SurfaceBreakdown(
        total=rtti + internal + public, rtti=rtti, internal=internal, public=public
    )


@dataclass(frozen=True)
class ReportSummary:
    """The report's top-level counts and compatibility percentages."""

    breaking: int
    source_breaks: int
    risk_count: int
    #: Genuine API-growth ``COMPATIBLE``-verdict changes only (``ADDITION_
    #: KINDS``) -- **not** every ``COMPATIBLE`` finding. Before
    #: ``report_schema_version`` 4.0 this field counted every ``COMPATIBLE``
    #: change, additions and quality issues (e.g. ``public_surface_shrank``,
    #: a net *decrease*) alike -- a real bug (new defect 4): 3.13 added
    #: :attr:`quality_issues` specifically to *name* the non-addition
    #: subset polluting this field, but left the field itself inflated,
    #: so a consumer reading ``compatible_additions`` alone still read a
    #: shrink as if it were growth. This field now counts only
    #: :attr:`quality_issues`'s complement within the compatible set --
    #: ``compatible_additions + quality_issues`` equals the old (3.14 and
    #: earlier) ``compatible_additions`` total, the invariant every existing
    #: consumer of the old field can reconstruct from the new pair (the fix
    #: first shipped as a MINOR 3.15 bump; a field's own meaning changing is
    #: breaking under this schema's own policy, so it was renumbered to the
    #: MAJOR 4.0 -- see ``schemas/__init__.py``'s own history comment).
    #: ``workflows/release_members.py``'s per-library
    #: ``"compatible_additions"`` entry now calls :func:`build_summary`
    #: directly to stay consistent with this field (Codex review, findings-
    #: fixes round 10/11 -- it previously computed its own, still-inflated
    #: total independently, and ``pr_comment.py``'s ``_release_lib_row``
    #: compounded the gap with its own now-removed re-subtraction).
    compatible_additions: int
    #: The ``COMPATIBLE`` changes that are neither a genuine addition
    #: (``ADDITION_KINDS``) nor an informational outcome
    #: (``INFORMATIONAL_KINDS``, :attr:`informational`) -- e.g. a std-symbol
    #: leak. :attr:`compatible_additions` above no longer includes this
    #: subset (report_schema_version 4.0). Introduced in
    #: ``report_schema_version`` 3.13; narrowed in 6.0 (ADR-078), when the
    #: informational outcomes it used to hold (``public_surface_shrank``,
    #: ``declaration_identity_unchanged``, ...) moved to
    #: :attr:`informational` -- the pre-6.0 value is
    #: ``quality_issues + informational``.
    quality_issues: int
    total_changes: int
    binary_compatibility_pct: float
    affected_pct: float
    #: The change-versus-inventory split (``report/change_inventory.py``):
    #: which of :attr:`total_changes` the comparison actually *observed*
    #: versus which is standing cross-source hygiene inventory present
    #: identically on both sides. The four verdict counters above stay
    #: inclusive -- their meaning is fixed by every existing consumer --
    #: so this is the field a reader (or a headline) consults to avoid
    #: announcing pre-existing debt as this release's risk.
    inventory: ChangeInventorySplit
    #: ADR-078 (report_schema_version 6.0): ``COMPATIBLE`` findings recording
    #: that nothing a consumer can act on changed (``INFORMATIONAL_KINDS`` --
    #: e.g. ``declaration_identity_unchanged``, ``public_surface_grew``).
    #: Disjoint from :attr:`compatible_additions` and :attr:`quality_issues`;
    #: the three sum to every ``COMPATIBLE`` finding. Defaulted so a caller
    #: building the pre-6.0 shape keeps working.
    informational: int = 0
    removed_exports: int = 0
    removal_detector_findings: int = 0


@dataclass(frozen=True)
class CompatibilityMetrics:
    """ABICC-style compatibility counters. **Read the units before using one.**

    Both percentages mix two different counting units, which is a real
    limitation of the metric rather than an implementation detail a consumer
    may round away:

    * :attr:`breaking_count` counts **findings** whose effective verdict is
      ``BREAKING`` -- not unique affected symbols. Two breaking findings
      about one function count twice.
    * :attr:`binary_compatibility_pct` is
      ``(old_symbol_count - breaking_count) / old_symbol_count * 100`` --
      so its numerator is a *finding* count and its denominator is the old
      side's **exported symbol** count. A library with ten exports and two
      breaking findings about one symbol reports 80%, though only one of
      its ten symbols is actually broken. It is an ABICC-compatible
      heuristic, not "the percentage of symbols that stayed compatible".
    * When ``old_symbol_count`` is unknown it falls back to a ratio over
      ``len(changes)``, a third unit again, and :attr:`affected_pct`
      degrades to ``0.0`` -- which is *missing denominator information*, not
      a claim that nothing is affected. A consumer must not reconstruct a
      symbol count from these percentages: they are lossy in both the
      rounding and the unit.

    Consequences for reporting, recorded here because they have already been
    got wrong: a renderer must not present either percentage as a confidence
    score, as an assurance level, or as "N% of symbols are compatible", and
    must not put one in a headline where a reviewer will read it as one of
    those. Explicit counts (the breaking/review/safe totals, and the
    entity-by-operation rollup in ``report/change_summary.py``) say what
    actually happened without the unit mismatch. Redesigning the metric
    belongs here, in its shared semantic owner, with consistent behaviour
    across JSON/HTML/Markdown -- never as a second, comment-only formula.
    See ``docs/contribute/known-gaps.md``'s "compatibility percentage"
    entry.
    """

    breaking_count: int
    binary_compatibility_pct: float
    affected_pct: float


def compatibility_metrics(
    changes: Sequence[HasKind],
    old_symbol_count: int | None = None,
    *,
    policy: str | None = None,
    kind_sets: KindSets | None = None,
    policy_file: object | None = None,
    effective_verdicts: Sequence[object] | None = None,
) -> CompatibilityMetrics:
    """Compute canonical ABICC-style binary compatibility counters/percentages.

    Without *policy*/*kind_sets*/*policy_file*/*effective_verdicts*,
    ``breaking_count`` counts raw ``ChangeKind`` membership in the canonical
    ``_BREAKING_KINDS`` set — which disagrees with a policy-demoted
    finding's *effective* verdict. A removal a policy file demotes to
    ``COMPATIBLE`` still carries its raw ``FUNC_REMOVED`` kind, so the
    canonical-kind count would report it as breaking (e.g. "0.0% binary
    compatibility") on the same page whose verdict banner reads
    ``COMPATIBLE`` (computed from the *effective* verdict) — a direct,
    visible contradiction. Passing *kind_sets* (from ``DiffResult.
    effective_kind_sets()``) and/or *policy_file* makes this metric agree
    with the verdict by counting each change's effective verdict instead of
    its raw kind. A named *policy* alone (e.g. ``plugin_abi``, with no
    ``kind_sets``/``policy_file``) must also take this path --
    ``effective_verdict_for_change`` resolves its own kind sets from
    *policy* when *kind_sets* is ``None`` (Codex review on #549) — or a
    policy-downgraded kind would still be counted as breaking here.

    *effective_verdicts*, when given, is a pre-resolved verdict per entry
    in *changes* (same order, same length) -- this metric then counts
    breaking membership from those instead of calling
    ``effective_verdict_for_change`` itself, and *policy*/*kind_sets*/
    *policy_file* are ignored. An ADR-061 gap C caller with an already-
    completed ``ReportEnvelope`` passes ``[f.verdict for f in envelope.
    findings_for(changes)]`` here: a dated ``PolicyFile.reclassify`` rule's
    expiry is resolved against *today*, so recomputing from raw policy
    inputs every render (rather than reading the envelope's own,
    already-resolved verdict) could change this page's percentage after
    the rule expires even though the envelope's shared document was frozen
    before that (Codex review, fresh evidence).
    """
    if effective_verdicts is not None:
        from .policy.classification import Verdict as _Verdict

        breaking_count = sum(1 for v in effective_verdicts if v == _Verdict.BREAKING)
    elif policy is not None or kind_sets is not None or policy_file is not None:
        from .policy.classification import Verdict as _Verdict
        from .policy.severity import effective_verdict_for_change

        breaking_count = sum(
            1
            for c in changes
            if effective_verdict_for_change(
                c,
                policy=policy,
                kind_sets=kind_sets,
                policy_file=policy_file,
            )
            == _Verdict.BREAKING
        )
    else:
        breaking_count = sum(1 for c in changes if c.kind in _BREAKING_KINDS)

    if breaking_count == 0:
        bc_pct = 100.0
    elif old_symbol_count and old_symbol_count > 0:
        bc_pct = max(0.0, (old_symbol_count - breaking_count) / old_symbol_count * 100)
    else:
        total = len(changes)
        bc_pct = max(0.0, (total - breaking_count) / total * 100) if total > 0 else 0.0

    if old_symbol_count and old_symbol_count > 0:
        affected_pct = min(100.0, breaking_count / old_symbol_count * 100)
    else:
        affected_pct = 0.0

    return CompatibilityMetrics(
        breaking_count=breaking_count,
        binary_compatibility_pct=bc_pct,
        affected_pct=affected_pct,
    )


def build_summary(
    result: DiffResult, *, findings: Sequence[ReportFinding] | None = None
) -> ReportSummary:
    """Build the canonical per-run summary counts.

    *findings* (ADR-061 gap C), when given, is an envelope's own already-
    resolved ``ReportFinding`` sequence (one per ``result.changes``) --
    every count below is then read from it instead of independently
    recomputing via ``policy.evaluate.evaluate(result)``/
    ``classify_effective_change``, which could disagree with the envelope's
    frozen verdicts/categories once a dated ``PolicyFile.reclassify`` rule
    expires between construction and render (Codex review, fresh evidence).
    ``None`` keeps the prior, independently-resolved behaviour.
    """
    from .policy.classification import Verdict
    from .policy.severity import IssueCategory, classify_effective_change

    evaluated = evaluated_changes(result)
    finding_by_id: dict[int, ReportFinding] = (
        {id(f.change): f for f in findings} if findings is not None else {}
    )

    def verdict_of(c: Change) -> Verdict:
        return verdict_for(
            c,
            result,
            finding=finding_by_id[id(c)] if findings is not None else None,
        )

    breaking = [c for c in evaluated if verdict_of(c) == Verdict.BREAKING]
    source_breaks = [c for c in evaluated if verdict_of(c) == Verdict.API_BREAK]
    risk = [c for c in evaluated if verdict_of(c) == Verdict.COMPATIBLE_WITH_RISK]
    compatible = [c for c in evaluated if verdict_of(c) == Verdict.COMPATIBLE]

    # Codex review, fresh evidence: a bare `c.kind not in ADDITION_KINDS`
    # test reads the finding's *raw* kind, not its *effective* category --
    # a per-finding modulation (a `reclassify:` rule, or an
    # `effective_verdict` override) can move a finding into `compatible`
    # (COMPATIBLE effective verdict) whose raw kind disagrees with what
    # that modulation actually decided. With *findings* given, its own
    # already-resolved ``category`` is reused instead of a second
    # ``classify_effective_change`` call.
    def category_of(c: Change) -> IssueCategory:
        if findings is not None:
            return finding_by_id[id(c)].category
        return classify_effective_change(
            c,
            policy=result.policy,
            kind_sets=effective_kind_sets(result),
            policy_file=result.policy_file,
            verdict=Verdict.COMPATIBLE,
        )

    compatible_categories = [category_of(c) for c in compatible]
    quality_issues = compatible_categories.count(IssueCategory.QUALITY_ISSUES)
    # ADR-078: a finding recording that nothing changed is neither growth nor
    # a quality problem, so it is counted on its own.
    informational = compatible_categories.count(IssueCategory.INFORMATIONAL)

    # ADR-049 D1: the percentages are the compatibility axis, so they read
    # the same evaluated subset the four buckets above do. Passing every
    # change here let a run report `verdict: NO_CHANGE` and `breaking: 0`
    # beside `binary_compatibility_pct: 0.0` and `affected_pct: 100.0`,
    # because the metrics still counted a finding contract evaluation had
    # excluded (Codex review, confirmed with a proven-out-of-contract
    # layout change). `total_changes` deliberately stays over *all*
    # changes: it is a count of what the report shows, not of what scored,
    # and an excluded finding is still shown.
    metrics = compatibility_metrics(
        evaluated,
        result.old_symbol_count,
        policy=result.policy,
        kind_sets=effective_kind_sets(result),
        policy_file=result.policy_file,
        effective_verdicts=(
            [verdict_of(c) for c in evaluated] if findings is not None else None
        ),
    )
    from .report.weak_removals import removal_counts

    removed, findings_count = removal_counts(breaking)
    return ReportSummary(
        removed_exports=removed,
        removal_detector_findings=findings_count,
        breaking=len(breaking),
        source_breaks=len(source_breaks),
        risk_count=len(risk),
        # compatible_additions excludes quality_issues (report_schema_version
        # 4.0's compatible_additions correction) -- origin/main's own
        # ADR-061 "reuse the envelope" rewrite of this function (PR #1193)
        # reintroduced the pre-4.0 `len(compatible)` total here, which this
        # merge resolution restores to the additions-only value (Codex
        # review, findings-fixes round 10/11's original fix).
        compatible_additions=len(compatible) - quality_issues - informational,
        quality_issues=quality_issues,
        informational=informational,
        total_changes=len(result.changes),
        binary_compatibility_pct=metrics.binary_compatibility_pct,
        affected_pct=metrics.affected_pct,
        inventory=compute_change_inventory(result.changes, evaluated, verdict_of),
    )
