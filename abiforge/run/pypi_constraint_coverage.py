# SPDX-License-Identifier: Apache-2.0
"""Summarize constraint AST evidence for PyPI wheel comparisons."""

from __future__ import annotations

from typing import Any

from abicheck.model.concept_constraint import CONJUNCTIVE_PREFIX, split_table_key


def coverage_gate_passes(row: dict[str, Any], coverage: dict[str, Any]) -> bool:
    """Accept a complete AST scope or an inventory with no changed headers."""
    if row.get("status") == "inventory_unavailable":
        return False
    if coverage["status"] == "complete":
        return True
    return (
        coverage["selection"] == "all_changed"
        and coverage["status"] == "no_selected_entries"
        and (
            row.get("status") in {"header_metadata_equal", "no_header_members"}
            or row.get("probe_status") == "no_cxx_entries"
        )
    )


def constrained_declaration_changes(
    old: dict[str, str], new: dict[str, str]
) -> dict[str, dict[str, str]]:
    """Retain the constraints on declarations only present in one AST table."""
    return {
        change: {
            key: present[key]
            for key in sorted(present.keys() - absent.keys())
            if split_table_key(key)[0] in {"concept", "template", "lambda", "member"}
            and present[key] not in {"", CONJUNCTIVE_PREFIX}
        }
        for change, present, absent in (("added", new, old), ("removed", old, new))
    }


def constraint_coverage(row: dict[str, Any], selection: str) -> dict[str, Any]:
    """Summarize constraint evidence for the selected entries in one frontend."""
    comparison = row.get("constraint_comparison", {})
    covered = {
        entry: "compared"
        for batch in comparison.get("batches", [comparison])
        if batch.get("status") == "reported"
        and batch.get("comparison_scope") == "clang_constraint_tables"
        for entry in batch["entries"]
    }
    for side, batches in row.get("one_sided_constraint_capture", {}).items():
        for batch in batches:
            if batch["status"] == "captured":
                covered.update(dict.fromkeys(batch["entries"], f"captured_{side}"))
    selected = row["probes"].keys()
    entries = {entry: covered[entry] for entry in sorted(selected & covered.keys())}
    pending = sorted(selected - entries.keys())
    if row.get("probe_status") in {"inventory_unavailable", "scan_required"}:
        status = row["probe_status"]
    elif not selected:
        status = "no_selected_entries"
    elif not entries:
        status = "no_completed_entries"
    else:
        status = "partial" if pending else "complete"
    return {
        "status": status,
        "selection": selection,
        "selected_count": len(selected),
        "covered_count": len(entries),
        "entries": entries,
        "pending": pending,
    }
