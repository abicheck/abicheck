# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""Compact projection of a completed pair's canonical JSON facts."""

from __future__ import annotations

import json
from collections import Counter
from typing import cast

from .document import FrozenObject, ReportDocument
from .next_steps import published_steps

SUMMARY_SCHEMA_VERSION = "abicheck.compare-summary.v1"
_SYMBOL_LIMIT = 20


def render_compare_summary(document: ReportDocument) -> str:
    """Read the published rows without materializing a second full report."""
    report = dict(document.root.items)
    code = dict(cast(FrozenObject, report["exit"]).items)["code"]
    severity = report.get("severity")
    audit = dict(cast(FrozenObject, report["disposition_audit"]).items)
    counts: Counter[str] = Counter()
    removed: set[str] = set()
    for change in cast(tuple[FrozenObject, ...], report["changes"]):
        row = dict(change.items)
        kind = cast(str, row["kind"])
        counts[kind] += 1
        if kind == "func_removed":
            removed.add(cast(str, row["symbol"]))

    return json.dumps(
        {
            "schema_version": SUMMARY_SCHEMA_VERSION,
            "compatibility_verdict": report["verdict"],
            "severity_blocking": None
            if severity is None
            else dict(cast(FrozenObject, severity).items)["blocking"],
            "gate": {"passed": code == 0, "exit_code": code},
            "next_steps": published_steps(document),
            "change_counts": dict(sorted(counts.items())),
            "disposition_counts": {
                "detected": audit["detected_total"],
                **dict(cast(FrozenObject, audit["counts"]).items),
                "acknowledged": audit["acknowledged_total"],
            },
            "func_removed": {
                "count": len(removed),
                "symbols": sorted(removed)[:_SYMBOL_LIMIT],
                "truncated": len(removed) > _SYMBOL_LIMIT,
            },
        },
        separators=(",", ":"),
    )
