# SPDX-License-Identifier: Apache-2.0
"""Adapt abicheck constraint snapshots and compiler inputs for wheel campaigns."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from abicheck.compare.concept_constraints import diff_concept_constraint_tables
from abicheck.dumper_clang_errors import CLANG_AST_TIMEOUT_ENV
from abicheck.extract.cache_dep_manifest import read_depfile
from abicheck.extract.headers.ast_config import (
    MODULE_INTERFACE_SUFFIXES,
    clang_aggregate_text,
    clang_module_input,
)
from abicheck.model import AbiSnapshot
from abicheck.model.concept_constraint import (
    CONJUNCTIVE_PREFIX,
    NATIVE_TEXT_CONSTRAINTS,
    split_table_key,
)
from abicheck.model.header_exclusion_record import excluded_headers_from_toolchain
from abicheck.model.header_parse_coverage import header_parse_excluded
from abicheck.serialization import load_snapshot

__all__ = [
    "CLANG_AST_TIMEOUT_ENV",
    "MODULE_INTERFACE_SUFFIXES",
    "compare_constraint_snapshots",
    "dependency_translation_unit",
    "load_constraint_table",
    "main",
    "read_depfile",
]


def dependency_translation_unit(headers: list[Path], aggregate: Path) -> Path:
    module = clang_module_input(headers)
    if module is not None:
        return module
    aggregate.write_text(clang_aggregate_text(headers), encoding="utf-8")
    return aggregate


def load_constraint_table(path: str) -> tuple[dict[str, str] | None, list[str]]:
    snapshot = load_snapshot(path)
    table = snapshot.cxx_concept_constraints if snapshot.from_headers else None
    return table, _snapshot_dropped_headers(snapshot)


def _constrained_declaration_changes(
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


def _snapshot_dropped_headers(snapshot: AbiSnapshot) -> list[str]:
    return sorted(
        set(header_parse_excluded(snapshot))
        | set(excluded_headers_from_toolchain(snapshot.ast_toolchain))
    )


def compare_constraint_snapshots(old: str, new: str, report: Path) -> dict[str, Any]:
    tables = []
    dropped_headers = {}
    for side, path in (("old", old), ("new", new)):
        table, dropped = load_constraint_table(path)
        if table is None:
            return {"status": "constraint_evidence_unavailable", "side": side}
        if dropped:
            dropped_headers[side] = dropped
        tables.append(table)
    if dropped_headers:
        return {
            "status": "constraint_evidence_partial",
            "dropped_headers": dropped_headers,
        }
    before, after = tables
    if (NATIVE_TEXT_CONSTRAINTS in before) != (NATIVE_TEXT_CONSTRAINTS in after):
        return {"status": "constraint_evidence_incomparable"}
    findings = [
        {
            "kind": change.kind.value,
            "symbol": change.symbol,
            "description": change.description,
            "old_value": change.old_value,
            "new_value": change.new_value,
        }
        for change in diff_concept_constraint_tables(before, after)
    ]
    result = {
        "status": "reported",
        "comparison_scope": "clang_constraint_tables",
        "constraint_findings": findings,
        "constrained_declarations": _constrained_declaration_changes(before, after),
    }
    report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return {**result, "report": str(report)}


def main() -> None:
    from abicheck.cli import main as cli_main
    from abicheck.header_only_dump import header_constraints_only

    with header_constraints_only():
        cli_main()
