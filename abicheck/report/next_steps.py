# SPDX-License-Identifier: Apache-2.0
"""Bounded run-level guidance from the completed pair, independent of row filters."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, cast

from .document import FrozenObject, ReportDocument

_LIMIT = 3


def _step(key: str, message: str, topic: str) -> dict[str, str]:
    return {
        "id": key,
        "message": message,
        "command": f"abicheck compare --help-topic {topic}",
    }


def _evidence_steps(report: Mapping[str, Any]) -> list[dict[str, str]]:
    decision = report["exit"]
    assurance = report.get("analysis_assurance") or {}
    if (
        assurance.get("status") == "not_comparable"
        or report.get("assurance") == "none"
        or decision.get("not_comparable_contribution")
    ):
        return [
            _step(
                "align_inputs",
                "Regenerate both snapshots with matching extraction settings and scope before relying on this comparison.",
                "inputs",
            )
        ]
    steps = []
    if report["verdict"] == "UNCONFIRMED":
        steps.append(
            _step(
                "collect_types",
                "Collect matching public headers or debug symbols for each side missing type information. Regenerate saved snapshots before comparing again.",
                "headers",
            )
        )
    if (report.get("scope") or {}).get("manual_review_required"):
        steps.append(
            _step(
                "verify_scope",
                "Check the public header paths and include directories for each version, then verify which exports belong to the public API.",
                "headers",
            )
        )
    if (
        decision.get("contract_coverage_contribution")
        or report.get("contract_coverage_failures")
        or report["disposition_audit"]["counts"].get("unresolved_relevance")
    ):
        steps.append(
            _step(
                "complete_contract",
                "Inspect contract coverage failures and unresolved findings. Supply the missing evidence for the selected contract and rerun.",
                "contract",
            )
        )
    if decision.get("analysis_assurance_contribution") or decision.get(
        "evidence_contract_error_contribution"
    ):
        steps.append(
            _step(
                "complete_analysis",
                "Check analysis_assurance in the full JSON report and restore the missing inputs for the requested depth.",
                "evidence",
            )
        )
    return steps


def _compatibility_step(report: Mapping[str, Any]) -> dict[str, str] | None:
    verdict = report["verdict"]
    if verdict == "BREAKING":
        return _step(
            "verify_binary_consumers",
            "Test existing clients against the candidate binary. For comparisons with binary evidence, check affected imports with --used-by.",
            "used-by",
        )
    if verdict == "API_BREAK":
        return _step(
            "verify_source_consumers",
            "Compile downstream sources against the new public headers and update affected calls or restore the old declarations.",
            "headers",
        )
    if verdict == "COMPATIBLE_WITH_RISK":
        return _step(
            "verify_deployment",
            "Review the risk findings and test affected clients in the oldest supported runtime environment.",
            "dependencies",
        )
    return None


def compute_next_steps(report: Mapping[str, Any]) -> list[dict[str, str]]:
    """Keep technical compatibility separate from whether CI accepted the run."""
    evidence = _evidence_steps(report)
    if evidence and evidence[0]["id"] == "align_inputs":
        return evidence
    steps = []
    if evidence:
        steps.append(evidence.pop(0))
    if action := _compatibility_step(report):
        steps.append(action)
    steps.extend(evidence)
    decision = report["exit"]
    if decision.get("unused_rules_contribution"):
        steps.append(
            _step(
                "review_unused_rules",
                "Check unmatched policy and suppression rules against the current public surface.",
                "policy",
            )
        )
    if decision.get("additions_review_contribution") or report["summary"].get(
        "compatible_additions"
    ):
        steps.append(
            _step(
                "review_additions",
                "Confirm that the additions are intentional and document the new public API before release.",
                "policy",
            )
        )
    if decision.get("code") and not steps:
        steps.append(
            _step(
                "inspect_gate",
                "Inspect exit.reasons and the blocking findings in the full JSON report before retrying CI.",
                "output",
            )
        )
    if report["disposition_audit"]["counts"].get("suppressed"):
        steps.append(
            _step(
                "review_suppressions",
                "Verify the matched suppression rules and their reasons against the intended changes.",
                "suppress",
            )
        )
    return steps[:_LIMIT]


def published_steps(document: ReportDocument | None) -> list[dict[str, str]]:
    """Read only the small guidance block, even on very large reports."""
    if document is None:
        return []
    rows = dict(document.root.items).get("next_steps", ())
    return [
        cast(dict[str, str], dict(row.items))
        for row in cast(tuple[FrozenObject, ...], rows)
    ]


def steps_for(
    result: object, document: ReportDocument | None, severity_config: Any
) -> list[dict[str, str]]:
    """Direct Markdown/HTML callers may lack an envelope. Read just the
    same input facts in that case, without constructing a second report.
    """
    if document is not None:
        return published_steps(document)
    from ..checker_types import DiffResult
    from ..policy.analysis_assurance import analysis_assurance_report_dict
    from ..policy.coverage_ledger import coverage_failures_for_context
    from ..policy.effective_gate import EffectiveGate
    from ..policy.exit_decision_precedence import (
        resolve_compare_exit_decision_with_abort_axes,
    )
    from ..policy.unconfirmed_compatibility import report_compatibility
    from ..report_summary import build_summary
    from .change_json import scope_dict
    from .disposition_audit import disposition_audit_dict_reusing_document

    if not isinstance(result, DiffResult):
        return []
    return compute_next_steps(
        {
            "verdict": report_compatibility(result),
            "scope": scope_dict(result),
            "analysis_assurance": analysis_assurance_report_dict(result),
            "assurance": result.assurance,
            "exit": resolve_compare_exit_decision_with_abort_axes(
                result, EffectiveGate.from_severity(severity_config)
            ).to_dict(),
            "contract_coverage_failures": coverage_failures_for_context(
                result.contract_context
            )
            if result.contract_context is not None
            else (),
            "summary": {
                "compatible_additions": build_summary(result).compatible_additions
            },
            "disposition_audit": disposition_audit_dict_reusing_document(
                result, severity_config, None
            ),
        }
    )
