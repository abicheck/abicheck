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

"""Tests for the per-finding effective-category override (ADR-025 A4/D4.1)."""

from __future__ import annotations

from types import SimpleNamespace

from abicheck.checker_policy import (
    ChangeKind,
    EvidenceStatus,
    Verdict,
    compute_verdict,
    effective_category,
    evidence_status_for_change,
    evidence_status_for_result,
    has_binary_evidence,
    policy_kind_sets,
)
from abicheck.checker_types import DiffResult
from abicheck.model.change import Change
from abicheck.policy.evaluate import evaluate


def _change(kind: ChangeKind, **kw: object) -> Change:
    return Change(kind=kind, symbol="s", description="d", **kw)


def test_no_override_is_noop() -> None:
    # Without an override, classification is purely kind-based (today's behaviour).
    sets = policy_kind_sets("strict_abi")
    c = _change(ChangeKind.TYPE_SIZE_CHANGED)
    assert effective_category(c, *sets) == Verdict.BREAKING
    assert compute_verdict([c]) == Verdict.BREAKING


def test_call_proof_requires_true_and_respects_frozen_namespace() -> None:
    sets = policy_kind_sets("strict_abi")
    kind = ChangeKind.FUNC_PARAMS_CHANGED
    # HasKind only promises a kind. A partial record can carry call proof
    # without recording a namespace policy, or lack the proof altogether.
    assert effective_category(SimpleNamespace(kind=kind), *sets) is Verdict.BREAKING
    assert (
        effective_category(SimpleNamespace(kind=kind, binary_preserved=1), *sets)
        is Verdict.BREAKING
    )
    assert (
        effective_category(SimpleNamespace(kind=kind, binary_preserved=True), *sets)
        is Verdict.API_BREAK
    )
    frozen = _change(kind, binary_preserved=True, frozen_namespace_violation="abi_v1")
    assert effective_category(frozen, *sets) is Verdict.BREAKING
    overridden = _change(
        kind, binary_preserved=True, effective_verdict=Verdict.BREAKING
    )
    assert effective_category(overridden, *sets) is Verdict.BREAKING


def test_override_demotes_category() -> None:
    sets = policy_kind_sets("strict_abi")
    c = _change(ChangeKind.TYPE_SIZE_CHANGED, effective_verdict=Verdict.COMPATIBLE)
    # A breaking kind whose finding is demoted reads compatible everywhere.
    assert effective_category(c, *sets) == Verdict.COMPATIBLE
    assert compute_verdict([c]) == Verdict.COMPATIBLE


def test_override_only_affects_its_own_finding() -> None:
    demoted = _change(
        ChangeKind.TYPE_SIZE_CHANGED, effective_verdict=Verdict.COMPATIBLE
    )
    sibling = _change(ChangeKind.TYPE_SIZE_CHANGED)  # same kind, no override
    # The sibling stays breaking; the worst category wins overall.
    assert compute_verdict([demoted, sibling]) == Verdict.BREAKING


def test_override_can_raise_category() -> None:
    c = _change(
        ChangeKind.TYPE_FIELD_ADDED_COMPATIBLE, effective_verdict=Verdict.BREAKING
    )
    assert compute_verdict([c]) == Verdict.BREAKING


def test_diffresult_properties_honor_override() -> None:
    demoted = _change(
        ChangeKind.TYPE_SIZE_CHANGED, effective_verdict=Verdict.COMPATIBLE
    )
    breaking_kept = _change(ChangeKind.FUNC_REMOVED)
    dr = DiffResult(
        old_version="1", new_version="2", library="l", changes=[demoted, breaking_kept]
    )
    # The demoted finding moves out of `breaking` into `compatible`; the real
    # break stays in `breaking`.
    assert demoted not in evaluate(dr).breaking
    assert demoted in evaluate(dr).compatible
    assert breaking_kept in evaluate(dr).breaking


def test_compute_verdict_empty_is_no_change() -> None:
    assert compute_verdict([]) == Verdict.NO_CHANGE


# ---------------------------------------------------------------------------
# evidence_status_for_change (the epistemic-status label — policy-independent,
# anchored to the kind's own strict_abi-intrinsic category, NOT the
# policy-resolved verdict)
# ---------------------------------------------------------------------------


def test_evidence_status_breaking_kind_is_artifact_proven() -> None:
    c = _change(ChangeKind.FUNC_REMOVED)
    assert evidence_status_for_change(c) is EvidenceStatus.ARTIFACT_PROVEN


def test_evidence_status_api_break_kind_is_source_contract() -> None:
    c = _change(ChangeKind.FIELD_RENAMED)
    assert evidence_status_for_change(c) is EvidenceStatus.SOURCE_CONTRACT


def test_evidence_status_risk_kind_is_contextual_risk() -> None:
    c = _change(ChangeKind.ABI_RELEVANT_BUILD_FLAG_CHANGED)
    assert evidence_status_for_change(c) is EvidenceStatus.CONTEXTUAL_RISK


def test_evidence_status_none_for_compatible_kind() -> None:
    c = _change(ChangeKind.FUNC_ADDED)
    assert evidence_status_for_change(c) is None


def test_evidence_status_missing_evidence_kind_is_always_not_checkable() -> None:
    c = _change(ChangeKind.EVIDENCE_REQUIRED_MISSING)
    assert evidence_status_for_change(c) is EvidenceStatus.NOT_CHECKABLE


def test_evidence_status_ignores_effective_verdict_override() -> None:
    # A per-finding effective_verdict override does NOT move evidence_status,
    # unlike severity/effective_category. This field is set by more than one
    # mechanism (ADR-027 A4 pattern modulation, but also ADR-033 D7's
    # evidence-policy ceiling — see the regression test below) and there is
    # no way to tell which one set it, so none of them are trusted.
    demoted = _change(ChangeKind.FUNC_REMOVED, effective_verdict=Verdict.COMPATIBLE)
    assert evidence_status_for_change(demoted) is EvidenceStatus.ARTIFACT_PROVEN

    promoted = _change(ChangeKind.FUNC_ADDED, effective_verdict=Verdict.BREAKING)
    assert evidence_status_for_change(promoted) is None


def test_evidence_status_ignores_named_policy_kind_set_reassignment() -> None:
    # Regression (Codex review): plugin_abi folds every RISK_KINDS member into
    # its *breaking* set for gating purposes — effective_category resolves
    # this finding to BREAKING under that policy. evidence_status must NOT
    # follow that policy-driven reclassification: it stays contextual_risk,
    # because no new evidence proved a shipped ABI break — only the active
    # policy decided this class of risk should fail the build.
    c = _change(ChangeKind.ABI_RELEVANT_BUILD_FLAG_CHANGED)
    sets = policy_kind_sets("plugin_abi")
    resolved = effective_category(c, *sets)
    assert resolved == Verdict.BREAKING  # policy-resolved verdict escalates...
    assert (
        evidence_status_for_change(c) is EvidenceStatus.CONTEXTUAL_RISK
    )  # ...but evidence_status doesn't follow it


def test_evidence_status_ignores_evidence_policy_ceiling() -> None:
    # Regression (Codex review): buildsource.evidence_policy.apply_evidence_policy
    # also drives Change.effective_verdict — sweeping a whole category of
    # build-context/source-only findings to a uniform verdict per a
    # PolicyFile evidence_policy knob (build_context_drift/source_only_findings/
    # graph_risk_findings, ADR-033 D7). That's the same kind of blanket gating
    # sweep as plugin_abi's kind-set reassignment, just via a different field,
    # so evidence_status must not follow it either.
    from abicheck.buildsource.evidence_policy import apply_evidence_policy

    findings = [_change(ChangeKind.ABI_RELEVANT_BUILD_FLAG_CHANGED)]

    class _FakePolicyFile:
        def evidence_verdict(self, category, *, abi_relevant):
            return Verdict.BREAKING  # ceiling escalates the whole bucket

    apply_evidence_policy(findings, "build_context", _FakePolicyFile())
    c = findings[0]
    assert c.effective_verdict == Verdict.BREAKING  # the ceiling took effect...
    assert (
        evidence_status_for_change(c) is EvidenceStatus.CONTEXTUAL_RISK
    )  # ...but evidence_status still reflects the kind's own evidence tier


# ---------------------------------------------------------------------------
# has_binary_evidence / evidence_status_for_result (P0 evidence-provider
# audit): a comparison-level refinement on top of evidence_status_for_change
# — "artifact_proven" must not survive a comparison positively known to have
# never examined a real binary.
# ---------------------------------------------------------------------------


def test_has_binary_evidence_true_for_elf_tier() -> None:
    assert has_binary_evidence(["header", "elf"]) is True


def test_has_binary_evidence_true_for_empty_unknown_tiers() -> None:
    assert has_binary_evidence([]) is True


def test_has_binary_evidence_false_for_header_only() -> None:
    assert has_binary_evidence(["header"]) is False


def test_evidence_status_for_result_downgrades_artifact_proven_to_unattributed() -> (
    None
):
    c = _change(ChangeKind.FUNC_REMOVED)
    assert evidence_status_for_result(c, ["header"]) is EvidenceStatus.UNATTRIBUTED


def test_evidence_status_for_result_keeps_artifact_proven_with_binary_evidence() -> (
    None
):
    # A real ELF-observed removal: symbol_binding is stamped from the
    # snapshot's own symbol table, the same as diff_symbols._check_removed_
    # function does for a genuine removal.
    c = _change(ChangeKind.FUNC_REMOVED, symbol_binding="global")
    assert (
        evidence_status_for_result(c, ["header", "elf"])
        is EvidenceStatus.ARTIFACT_PROVEN
    )


def test_evidence_status_for_result_downgrades_unattributed_finding_despite_elf_tier() -> (
    None
):
    # ADR-068 finding C: a comparison that DID examine a real ELF symbol
    # table can still produce a BREAKING_KINDS finding synthesized from
    # header-only evidence with no corresponding export (e.g. a header-only
    # overload-set member never matched against a mangled ELF symbol). The
    # comparison-level evidence_tiers check alone can't see this -- only the
    # finding's own unset symbol_binding can.
    c = _change(ChangeKind.FUNC_REMOVED)  # symbol_binding left unset
    assert (
        evidence_status_for_result(c, ["header", "elf"]) is EvidenceStatus.UNATTRIBUTED
    )


def test_impact_for_unattributed_appends_evidence_caveat() -> None:
    """Finding C(ii): FUNC_REMOVED's static impact text unconditionally
    asserts the dynamic linker will refuse to load/crash -- true only when
    a real symbol-table entry backs the finding. An UNATTRIBUTED finding
    (evidence_status_for_result's own downgrade, tested above) must get a
    caveat, not the same unconditional claim an ARTIFACT_PROVEN finding of
    the same kind carries."""
    from abicheck.checker_policy import impact_for

    base = impact_for(ChangeKind.FUNC_REMOVED)
    assert "fail to load" in base
    hedged = impact_for(ChangeKind.FUNC_REMOVED, EvidenceStatus.UNATTRIBUTED)
    assert hedged.startswith(base)
    assert hedged != base
    assert "available evidence does not fully confirm" in hedged


def test_impact_for_artifact_proven_is_unchanged() -> None:
    from abicheck.checker_policy import impact_for

    base = impact_for(ChangeKind.FUNC_REMOVED)
    assert impact_for(ChangeKind.FUNC_REMOVED, EvidenceStatus.ARTIFACT_PROVEN) == base
    assert impact_for(ChangeKind.FUNC_REMOVED, None) == base
    assert impact_for(ChangeKind.FUNC_REMOVED) == base


def test_reporter_json_impact_carries_the_unattributed_caveat() -> None:
    """End-to-end: a downgraded finding's rendered JSON `impact` field
    carries the evidence caveat, not the bare unconditional claim."""
    from abicheck.report.change_json import (
        change_to_dict,
    )

    c = _change(ChangeKind.FUNC_REMOVED)  # symbol_binding left unset
    d = change_to_dict(c, evidence_tiers=["header", "elf"])
    assert d["evidence_status"] == EvidenceStatus.UNATTRIBUTED.value
    assert "available evidence does not fully confirm" in d["impact"]


def test_reporter_json_impact_stays_bare_when_artifact_proven() -> None:
    from abicheck.report.change_json import (
        change_to_dict,
    )

    c = _change(ChangeKind.FUNC_REMOVED, symbol_binding="global")
    d = change_to_dict(c, evidence_tiers=["header", "elf"])
    assert d["evidence_status"] == EvidenceStatus.ARTIFACT_PROVEN.value
    assert "available evidence does not fully confirm" not in d["impact"]


def test_leaf_mode_markdown_impact_carries_the_unattributed_caveat() -> None:
    """Codex review, fresh evidence: `--report-mode leaf` still called
    `_change_row`/`_not_evaluated_mapping` with no `evidence_tiers` after
    the full-mode view was fixed, leaving the overclaim in leaf reports."""
    from abicheck.report.dispatch_markdown import to_markdown

    c = _change(ChangeKind.FUNC_REMOVED)  # symbol_binding left unset
    result = DiffResult(
        old_version="1.0",
        new_version="2.0",
        library="libx.so",
        changes=[c],
        verdict=Verdict.BREAKING,
        evidence_tiers=["header", "elf"],
    )
    md = to_markdown(result, report_mode="root-cause")
    assert "available evidence does not fully confirm" in md


def test_root_cause_mode_markdown_impact_carries_the_unattributed_caveat() -> None:
    """Codex review, fresh evidence: `--report-mode root-cause` still called
    `_format_change_md` with no `evidence_tiers` after full/leaf were fixed,
    leaving the overclaim in root-cause reports."""
    from abicheck.report.dispatch_markdown import to_markdown

    c = _change(ChangeKind.FUNC_REMOVED)  # symbol_binding left unset
    result = DiffResult(
        old_version="1.0",
        new_version="2.0",
        library="libx.so",
        changes=[c],
        verdict=Verdict.BREAKING,
        evidence_tiers=["header", "elf"],
    )
    md = to_markdown(result, report_mode="root-cause")
    assert "available evidence does not fully confirm" in md


def test_html_report_impact_carries_the_unattributed_caveat() -> None:
    """Codex review, fresh evidence: the HTML renderer's `compute_full_change_rows`
    was still called with no `evidence_tiers` after JSON/Markdown were fixed,
    leaving the overclaim in HTML reports."""
    from abicheck.report.html_compute import build_html_document
    from abicheck.report.render_html_document import render_html_document

    c = _change(ChangeKind.FUNC_REMOVED)  # symbol_binding left unset
    result = DiffResult(
        old_version="1.0",
        new_version="2.0",
        library="libx.so",
        changes=[c],
        verdict=Verdict.BREAKING,
        evidence_tiers=["header", "elf"],
    )
    doc = build_html_document(result, lib_name="libx.so")
    html = render_html_document(doc)
    assert "available evidence does not fully confirm" in html


def test_leaf_mode_type_change_row_carries_the_unattributed_caveat() -> None:
    """CodeRabbit review: `_change_row` computes the evidence-qualified
    `impact` for every row, but `--report-mode leaf`'s *type*-change section
    renderer (`_render_leaf_type_change_row`, for a `ChangeKind` in
    `_ROOT_TYPE_CHANGE_KINDS`) never read `row["impact"]` at all -- unlike
    the non-type-change row renderer (`_render_change_row`), which does. So
    a type-kind finding's leaf-mode heading carried no impact text
    whatsoever, evidence-qualified or otherwise, even though the JSON/full
    Markdown/HTML/SARIF surfaces for the identical finding all did."""
    from abicheck.report.dispatch_markdown import to_markdown

    c = _change(ChangeKind.TYPE_SIZE_CHANGED)  # symbol_binding left unset
    result = DiffResult(
        old_version="1.0",
        new_version="2.0",
        library="libx.so",
        changes=[c],
        verdict=Verdict.BREAKING,
        evidence_tiers=["header"],  # no binary evidence -> UNATTRIBUTED
    )
    md = to_markdown(result, report_mode="root-cause")
    assert "available evidence does not fully confirm" in md


def test_sarif_impact_carries_the_unattributed_caveat() -> None:
    """Codex review, fresh evidence: SARIF's per-result message was never
    given the evidence caveat -- only the kind-level (shared-across-findings)
    rule `fullDescription` carried impact text at all, unconditionally --
    leaving the overclaim (or rather, the missing caveat) in SARIF reports."""
    from abicheck.sarif import to_sarif

    c = _change(ChangeKind.FUNC_REMOVED)  # symbol_binding left unset
    result = DiffResult(
        old_version="1.0",
        new_version="2.0",
        library="libx.so",
        changes=[c],
        verdict=Verdict.BREAKING,
        evidence_tiers=["header", "elf"],
    )
    doc = to_sarif(result)
    msg = doc["runs"][0]["results"][0]["message"]["text"]
    assert "available evidence does not fully confirm" in msg


def test_sarif_impact_stays_bare_when_artifact_proven() -> None:
    from abicheck.sarif import to_sarif

    c = _change(ChangeKind.FUNC_REMOVED, symbol_binding="global")
    result = DiffResult(
        old_version="1.0",
        new_version="2.0",
        library="libx.so",
        changes=[c],
        verdict=Verdict.BREAKING,
        evidence_tiers=["header", "elf"],
    )
    doc = to_sarif(result)
    msg = doc["runs"][0]["results"][0]["message"]["text"]
    assert "available evidence does not fully confirm" not in msg


def test_evidence_status_for_result_symbol_binding_check_is_elf_only() -> None:
    # symbol_binding mirrors Function.elf_binding/Variable.elf_binding and is
    # never populated on a PE/Mach-O run regardless of evidence quality --
    # the per-finding check must not fire there, or every genuine PE/Mach-O
    # removal would be misdowngraded.
    c = _change(ChangeKind.FUNC_REMOVED)  # symbol_binding left unset
    assert (
        evidence_status_for_result(c, ["header", "pe"])
        is EvidenceStatus.ARTIFACT_PROVEN
    )
    assert (
        evidence_status_for_result(c, ["header", "macho"])
        is EvidenceStatus.ARTIFACT_PROVEN
    )


def test_evidence_status_for_result_symbol_binding_check_is_kind_scoped() -> None:
    # Most BREAKING_KINDS members (e.g. TYPE_SIZE_CHANGED) never populate
    # symbol_binding regardless of how solid their evidence is -- the
    # per-finding check must only apply to the kinds whose own detector
    # actually stamps it.
    c = _change(ChangeKind.TYPE_SIZE_CHANGED)  # symbol_binding N/A for this kind
    assert (
        evidence_status_for_result(c, ["header", "elf"])
        is EvidenceStatus.ARTIFACT_PROVEN
    )


def test_evidence_status_for_result_defaults_to_unknown_tiers() -> None:
    # Default () argument matches evidence_status_for_change's own behaviour
    # for a caller that can't thread DiffResult.evidence_tiers through.
    c = _change(ChangeKind.FUNC_REMOVED)
    assert evidence_status_for_result(c) is EvidenceStatus.ARTIFACT_PROVEN
    assert evidence_status_for_result(c) == evidence_status_for_change(c)


def test_evidence_status_for_result_leaves_non_artifact_proven_kinds_unaffected() -> (
    None
):
    # SOURCE_CONTRACT/CONTEXTUAL_RISK/NOT_CHECKABLE/None are untouched by
    # evidence_tiers -- only ARTIFACT_PROVEN is ever downgraded.
    source = _change(ChangeKind.FIELD_RENAMED)
    assert (
        evidence_status_for_result(source, ["header"]) is EvidenceStatus.SOURCE_CONTRACT
    )

    risk = _change(ChangeKind.ABI_RELEVANT_BUILD_FLAG_CHANGED)
    assert (
        evidence_status_for_result(risk, ["header"]) is EvidenceStatus.CONTEXTUAL_RISK
    )

    missing = _change(ChangeKind.EVIDENCE_REQUIRED_MISSING)
    assert (
        evidence_status_for_result(missing, ["header"]) is EvidenceStatus.NOT_CHECKABLE
    )

    compatible = _change(ChangeKind.FUNC_ADDED)
    assert evidence_status_for_result(compatible, ["header"]) is None
