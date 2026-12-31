# SPDX-License-Identifier: Apache-2.0
"""Adapt direct Markdown and HTML calls without an existing report document."""

from __future__ import annotations

from typing import Any

from .document import ReportDocument
from .next_steps import compute_next_steps, published_steps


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
