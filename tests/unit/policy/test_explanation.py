# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Every finding explains itself: consequence, consumer step, maintainer remedy (ADR-099)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

import abicheck
from abicheck.checker import Change, ChangeKind, DiffResult, Verdict
from abicheck.model.change_catalog.assembled import REGISTRY
from abicheck.model.change_catalog.guidance import (
    GUIDANCE,
    ConsumerAction,
    build_guidance,
)
from abicheck.policy.explanation import (
    REASON_TEXT,
    VERDICT_RANK,
    consequence_for,
    consumer_action_for,
    maintainer_action_for,
)
from abicheck.policy.severity import IssueCategory
from abicheck.report.document_builder import build_report_document
from abicheck.report.sarif_properties import rule_for
from tests._explanation_checks import explanation_problems

PACKAGE = Path(abicheck.__file__).parent
DOCS = PACKAGE.parent / "docs"
KINDS = sorted(ChangeKind, key=lambda k: k.value)
GRADES = [v for v in Verdict if v is not Verdict.NO_CHANGE]

#: Words that describe abicheck's code, not the library being compared.
_INTERNALS = re.compile(
    r"[Tt]h(?:is|e) detector|\bparse_\w+|\b_(?:check|append|diff)_\w+|--surface-metrics"
    r"|\bADR-\d|SourceEntity|TARGET_DEPENDS_ON|EXPORT_ONLY|\bRISK\b|\bAPI_BREAK\b"
    r"|\bBREAKING\b|\bG\d+'s\b"
)


def _graded(kind: ChangeKind, verdict: Verdict, reason: str = "some_code") -> Change:
    return Change(
        kind,
        "sym",
        "what happened",
        effective_verdict=verdict,
        modulation_reason=reason,
        modulation_rule="test-rule",
    )


def test_every_kind_has_exactly_one_guidance_row() -> None:
    assert set(GUIDANCE) == {k.value for k in KINDS}
    row = (ConsumerAction.NONE, "Do it.", ("a",))
    with pytest.raises(ValueError, match="more than one"):
        build_guidance([row, row])


@pytest.mark.parametrize("kind", KINDS, ids=lambda k: k.value)
def test_texts_are_written_for_the_reader(kind: ChangeKind) -> None:
    impact = REGISTRY.entries[kind.value].impact
    remedy = GUIDANCE[kind.value].maintainer
    assert remedy.endswith(".") and len(remedy) <= 160
    assert impact.strip() and "review the detailed finding" not in remedy.lower()
    assert not _INTERNALS.search(impact), _INTERNALS.search(impact)
    assert not _INTERNALS.search(remedy)


@pytest.mark.parametrize("kind", KINDS, ids=lambda k: k.value)
def test_an_evidence_downgrade_never_keeps_the_unconditional_consequence(
    kind: ChangeKind,
) -> None:
    default = REGISTRY.entries[kind.value].default_verdict
    impact = REGISTRY.entries[kind.value].impact
    for verdict in GRADES:
        text = consequence_for(_graded(kind, verdict, "why it is graded so"))
        if VERDICT_RANK[verdict] < VERDICT_RANK[default]:
            assert not text.startswith(impact)
            assert "why it is graded so" in text
            if verdict is Verdict.COMPATIBLE:
                assert impact not in text
        else:
            assert text == impact


@pytest.mark.parametrize("verdict", GRADES)
def test_a_policy_grade_never_rewrites_the_consequence(verdict: Verdict) -> None:
    # The user's evidence policy ceiling sets the grade and records no reason.
    change = Change(ChangeKind.FUNC_REMOVED, "f", "d", effective_verdict=verdict)
    assert consequence_for(change) == REGISTRY.entries["func_removed"].impact


@pytest.mark.parametrize("kind", KINDS, ids=lambda k: k.value)
def test_the_consumer_step_fits_the_grade(kind: ChangeKind) -> None:
    for category in IssueCategory:
        assert consumer_action_for(kind, Verdict.COMPATIBLE, category) in (
            ConsumerAction.NONE,
            ConsumerAction.REVIEW,
        )
    for verdict in GRADES:
        step = consumer_action_for(kind, verdict, IssueCategory.POTENTIAL_BREAKING)
        if verdict is Verdict.COMPATIBLE:
            continue
        assert step not in (ConsumerAction.NONE, ConsumerAction.REVIEW)
        if verdict is Verdict.API_BREAK:
            # A source break is what a rebuild runs into, not what it fixes.
            assert step is not ConsumerAction.REBUILD
        if verdict is Verdict.COMPATIBLE_WITH_RISK:
            assert step in (
                ConsumerAction.CHECK_DEPLOYMENT,
                ConsumerAction.CHECK_USAGE,
            )


@pytest.mark.parametrize(
    "kind",
    [
        # Independent oracle: C and C++ rules. The name or form is gone, so the
        # old source does not compile or link whatever it is built against.
        "func_removed",
        "var_removed",
        "func_deleted",
        "enum_member_removed",
        "field_renamed",
        "type_field_removed",
        "public_macro_removed",
        "constant_removed",
        "enum_became_scoped",
        "type_became_final",
        "method_access_changed",
        "param_default_value_removed",
        "field_became_const",
    ],
)
def test_gone_or_forbidden_entities_need_a_source_change(kind: str) -> None:
    assert GUIDANCE[kind].consumer is ConsumerAction.CHANGE_SOURCE


@pytest.mark.parametrize(
    "kind",
    [
        "type_size_changed",
        "type_field_offset_changed",
        "enum_member_value_changed",
        "func_virtual_added",
        "type_vtable_changed",
        "calling_convention_changed",
    ],
)
def test_layout_and_convention_changes_need_only_a_rebuild(kind: str) -> None:
    assert GUIDANCE[kind].consumer is ConsumerAction.REBUILD


def test_a_function_dropped_from_headers_but_still_exported() -> None:
    change = _graded(ChangeKind.FUNC_REMOVED, Verdict.API_BREAK)
    change.modulation_rule = "func_removed.export_kept"
    assert "still exports" in consequence_for(change)
    assert "fail to load" not in consequence_for(change)
    assert "header" in maintainer_action_for(change)


def test_every_reason_code_the_package_records_has_prose() -> None:
    """A code such as ``consumer-internal-use`` must not reach a reader raw."""
    codes: set[str] = set()
    for path in PACKAGE.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "modulation_reason" not in text:
            continue
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Assign):
                named = any(
                    getattr(t, "attr", "") == "modulation_reason" for t in node.targets
                )
            elif isinstance(node, ast.keyword):
                named = node.arg == "modulation_reason"
            else:
                continue
            value = node.value
            if named and isinstance(value, ast.Constant) and value.value:
                codes.add(value.value)
    codes = {c for c in codes if re.fullmatch(r"[a-z0-9]+(?:[-_][a-z0-9]+)+", c)}
    assert codes, "the scan found no reason code; it no longer sees the producers"
    # These are recorded on findings raised above or left at their kind's default,
    # whose consequence is the impact text.
    raised = {
        "anti-pattern-introduced",
        "handle-token-changed",
        "opaque-invariant-broken",
    }
    exact = {"declaration_removed_export_kept"}  # worded by its rule
    assert codes - raised - exact <= set(REASON_TEXT)


def test_an_unknown_code_is_not_shown_raw() -> None:
    text = consequence_for(_graded(ChangeKind.FUNC_REMOVED, Verdict.COMPATIBLE))
    assert "some_code" not in text


def _groups(changes: list[Change]) -> list[dict[str, object]]:
    result = DiffResult("1", "2", "lib.so", changes=changes, verdict=Verdict.BREAKING)
    return build_report_document(result).to_mapping()["review_groups"]  # type: ignore[no-any-return]


def test_no_review_group_is_a_placeholder_for_any_kind() -> None:
    changes = [Change(k, f"sym_{k.value}", f"saw {k.value}") for k in KINDS]
    groups = _groups(changes)
    assert len(groups) > 300
    for group in groups:
        assert group["consequence"] and group["consequence"] != group["observed"]
        assert group["action"]
        assert "Review the detailed finding" not in str(group["action"])


def test_the_most_severe_member_speaks_for_its_group() -> None:
    changes = [
        Change(ChangeKind.TYPE_VTABLE_CHANGED, "C", "a", qualified_name="C"),
        Change(
            ChangeKind.RTTI_INHERITANCE_CHANGED,
            "C",
            "b",
            qualified_name="C",
            effective_verdict=Verdict.COMPATIBLE,
            modulation_reason="r",
            modulation_rule="r",
        ),
    ]
    (group,) = _groups(changes)
    assert "must rebuild" in str(group["action"])


def test_every_kind_has_an_anchor_in_the_reference_page() -> None:
    page = DOCS / "reference" / "change-kind-explanations.md"
    headings = {
        line[4:]
        for line in page.read_text(encoding="utf-8").splitlines()
        if line.startswith("### ")
    }
    assert headings == {k.value for k in KINDS}
    for kind in KINDS:
        path, _, anchor = (
            rule_for(kind)["helpUri"].partition("/blob/main/")[2].partition("#")
        )
        assert DOCS.parent / path == page
        assert anchor in headings


_GOOD = {
    "kind": "func_removed",
    "symbol": "f",
    "severity": "breaking",
    "description": "f removed",
    "impact": "Programs fail to load.",
    "remediation": "Restore it.",
    "recommended_action": "source_change_required",
}


@pytest.mark.parametrize(
    ("edit", "problem"),
    [
        ({"impact": ""}, "no consequence"),
        ({"impact": "f removed"}, "repeats the description"),
        ({"remediation": None}, "no maintainer remedy"),
        ({"recommended_action": "review_recommended"}, "breaking, but asks"),
        ({"severity": "compatible"}, "compatible, but asks"),
        (
            {
                "severity": "compatible",
                "recommended_action": "review_recommended",
                "modulation_reason": "still exported",
            },
            "promises a failure",
        ),
        (
            {
                "severity": "api_break",
                "recommended_action": "recompile_and_relink_required",
            },
            "cannot fix a source break",
        ),
    ],
)
def test_the_report_check_catches_each_defect(
    edit: dict[str, object], problem: str
) -> None:
    assert explanation_problems({"changes": [_GOOD]}) == []
    (found,) = explanation_problems({"changes": [{**_GOOD, **edit}]})
    assert problem in found


def test_the_report_check_catches_a_placeholder_group() -> None:
    group = {
        "root_entity": "f",
        "observed": "f removed",
        "consequence": "f removed",
        "action": "Review the detailed finding and its evidence.",
    }
    assert len(explanation_problems({"review_groups": [group]})) == 2
