# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""What a compare report has to say about each finding (ADR-099).

Reads the JSON report alone, as a consumer would, so it does not depend on the
code that wrote the texts.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

#: Phrases that promise a certain failure of consumers already built.
_FAILURE = ("fail to load", "undefined symbol", "crash", "corruption")
_NEEDS_WORK = {
    "recompile_and_relink_required",
    "recompile_required",
    "source_change_required",
}
#: Breaks of the target system, not of the library's own contract. A consumer
#: rebuild fixes none of them: the old system still cannot run the library.
_DEPLOYMENT_BREAKS = {
    "macos_deployment_target_raised",
    "musllinux_glibc_dependency_detected",
    "platform_baseline_floor_raised",
    "sycl_plugin_removed",
}


def _finding_problems(change: Mapping[str, Any]) -> list[str]:
    impact = str(change.get("impact") or "")
    action = change.get("recommended_action")
    graded = change.get("modulation_reason") or change.get("modulation_rule")
    out = []
    if not impact.strip():
        out.append("no consequence")
    if impact.strip() == str(change.get("description", "")).strip():
        out.append("the consequence repeats the description")
    if not change.get("remediation"):
        out.append("no maintainer remedy")
    if change.get("severity") == "compatible":
        if action in _NEEDS_WORK:
            out.append(f"compatible, but asks consumers for {action}")
        if graded and any(phrase in impact.lower() for phrase in _FAILURE):
            out.append("graded compatible by evidence, but promises a failure")
    elif change.get("kind") in _DEPLOYMENT_BREAKS:
        if action != "verify_deployment_compatibility":
            out.append(f"a deployment break, but asks consumers for {action}")
    elif change.get("severity") == "breaking" and action not in _NEEDS_WORK:
        out.append(f"breaking, but asks consumers only for {action}")
    elif (
        change.get("severity") in {"source_break", "api_break"}
        and action == "recompile_and_relink_required"
    ):
        out.append("a rebuild cannot fix a source break")
    return out


def explanation_problems(report: Mapping[str, Any]) -> list[str]:
    """One line per finding or group that is unexplained or contradicts itself."""
    problems = [
        f"{change.get('kind')} {change.get('symbol')}: {problem}"
        for change in report.get("changes") or ()
        for problem in _finding_problems(change)
    ]
    for group in report.get("review_groups") or ():
        name = group.get("root_entity")
        if not group.get("consequence") or not group.get("action"):
            problems.append(f"group {name}: no consequence or action")
        elif group["consequence"] == group.get("observed"):
            problems.append(f"group {name}: the consequence repeats the observation")
        if "Review the detailed finding" in str(group.get("action")):
            problems.append(f"group {name}: placeholder action")
    return problems
