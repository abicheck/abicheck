# SPDX-License-Identifier: Apache-2.0
"""Shared JSON evidence and Markdown wording for binding-based reclassification."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import TYPE_CHECKING, Any

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..policy.classification import policy_kind_sets
from ..policy.gate_contribution import gate_contribution_for_change
from ..policy.reclassify import effective_verdict_for_change
from ..policy.reclassify_outcome import binding_reclassify_explanation
from ..report_model import VERDICT_TO_SEVERITY_LABEL
from .markdown_text import md_text
from .policy_facts import kind_sets_for

if TYPE_CHECKING:
    from ..checker_types import DiffResult
    from ..policy.severity import SeverityConfig


def kind_to_severity(kind: ChangeKind, policy: str) -> str:
    """Map a ChangeKind to its severity label under the given policy (FIX-G)."""
    breaking, api_break, compatible, risk = policy_kind_sets(policy)
    if kind in breaking:
        return "breaking"
    if kind in api_break:
        return "api_break"
    if kind in risk:
        return "risk"
    if kind in compatible:
        return "compatible"
    return "unknown"


def export_binding_policy(
    change: Change, policy_file: object | None, today: date | None = None
) -> dict[str, object] | None:
    facts = binding_reclassify_explanation(change, policy_file, today)
    if facts is None:
        return None
    return {"original_category": kind_to_severity(change.kind, "strict_abi"), **facts}


def export_binding_report_fields(
    change: Change,
    result: DiffResult,
    severity_config: SeverityConfig | None,
    today: date | None,
) -> dict[str, object]:
    audit = export_binding_policy(change, result.policy_file, today)
    if audit is None:
        return {}
    kind_sets = kind_sets_for(result)
    verdict = effective_verdict_for_change(
        change,
        policy=result.policy,
        kind_sets=kind_sets,
        policy_file=result.policy_file,
        today=today,
    )
    return {
        "export_binding_policy": audit,
        "severity": VERDICT_TO_SEVERITY_LABEL.get(verdict, "unknown"),
        "gate_contribution": gate_contribution_for_change(
            change,
            severity_config,
            policy=result.policy,
            kind_sets=kind_sets,
            policy_file=result.policy_file,
            today=today,
        ),
    }


def export_binding_policy_line(entry: Mapping[str, Any]) -> str | None:
    audit = entry.get("export_binding_policy")
    if not audit:
        return None
    binding = entry.get("symbol_binding")
    observed = f"{binding} (old ELF .dynsym)" if binding else "unknown"
    rules = ", ".join(
        f"rule {item['rule']} ({item['expected_binding']}) {item['reason'].replace('_', ' ')}"
        for item in audit["rules"]
    )
    category = entry.get("severity", entry.get("bucket"))
    return md_text(
        f"Export binding {observed}. {audit['original_category']} → {category}. "
        f"{rules}. Gate contribution {entry['gate_contribution']}."
    )
