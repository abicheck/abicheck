# SPDX-License-Identifier: Apache-2.0
"""Guidance is bounded, independent of display filters and never a gate."""

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.report.next_steps import compute_next_steps


def _report(**extra):
    return {
        "verdict": "NO_CHANGE",
        "exit": {"code": 0},
        "summary": {},
        "disposition_audit": {"counts": {}},
        **extra,
    }


@pytest.mark.parametrize(
    ("facts", "expected"),
    [
        ({"verdict": "COMPATIBLE_WITH_RISK"}, "verify_deployment"),
        ({"summary": {"compatible_additions": 1}}, "review_additions"),
        ({"exit": {"unused_rules_contribution": 1}}, "review_unused_rules"),
        ({"scope": {"manual_review_required": True}}, "verify_scope"),
        ({"exit": {"code": 1}}, "inspect_gate"),
        ({"exit": {"analysis_assurance_contribution": 1}}, "complete_analysis"),
        ({"contract_coverage_failures": [{"reason": "unknown"}]}, "complete_contract"),
        ({"disposition_audit": {"counts": {"suppressed": 2}}}, "review_suppressions"),
        ({"verdict": "UNCONFIRMED"}, "collect_types"),
        ({"verdict": "API_BREAK"}, "verify_source_consumers"),
        (
            {"verdict": "BREAKING", "analysis_assurance": {"status": "not_comparable"}},
            "align_inputs",
        ),
    ],
)
def test_advice_links_to_existing_help(facts, expected):
    steps = compute_next_steps(_report(**facts))
    assert [s["id"] for s in steps] == [expected]
    args = steps[0]["command"].split()
    assert args[0] == "abicheck"
    assert args[1:3] == ["compare", "--help-topic"]
    assert CliRunner().invoke(main, args[1:]).exit_code == 0


def test_evidence_and_technical_break_take_priority():
    facts = _report(
        verdict="BREAKING",
        scope={"manual_review_required": True},
        exit={
            "contract_coverage_contribution": 1,
            "analysis_assurance_contribution": 1,
        },
        summary={"compatible_additions": 1},
        disposition_audit={"counts": {"suppressed": 10}},
    )
    assert [s["id"] for s in compute_next_steps(facts)] == [
        "verify_scope",
        "verify_binary_consumers",
        "complete_contract",
    ]
