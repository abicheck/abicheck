# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import csv
import json
from collections import Counter
from io import StringIO
from itertools import product
from pathlib import Path

import pytest

from abiforge.run.sysv_boundary_audit import (
    RESEARCH,
    audit,
    obligations,
    saved_gprs,
    summary,
    trait_matrix,
    write_records,
    write_table,
)
from abiforge.run.two_build_profiles import classify_profiles

AXES = ("old.DWARF", "old.headers", "new.DWARF", "new.headers")
REFERENCE = frozenset(("old.headers", "new.headers"))
KIND = "base_class_offset_changed"
FINDING = {
    "kind": KIND,
    "symbol": "Derived",
    "field_name": "Base",
    "old_value": "64",
    "new_value": "128",
    "description": "Base moved from bit 64 to bit 128",
}


def measurements():
    before, after = [], []
    for flags in product((False, True), repeat=len(AXES)):
        old_dwarf, old_header, new_dwarf, new_header = flags
        applicable = (old_dwarf or old_header) and (new_dwarf or new_header)
        before.append(
            {
                "flags": flags,
                "status": "compared",
                "verdict": "NO_CHANGE",
                "findings": [],
            }
        )
        after.append(
            {
                "flags": flags,
                "status": "compared",
                "verdict": "BREAKING" if applicable else "UNCONFIRMED",
                "findings": [FINDING.copy()] if applicable else [],
            }
        )
    return before, after


def test_two_build_minima_preserve_asymmetric_alternatives() -> None:
    before, after = measurements()
    result = classify_profiles(AXES, before, after, REFERENCE, KIND, "BREAKING")
    assert {frozenset(profile) for profile in result["minimal_exact_profiles"]} == {
        frozenset((old, new)) for old, new in product(AXES[:2], AXES[2:])
    }
    assert result["valid_pairs"] == 16
    assert result["exact_matches"] == 9
    assert result["sufficient_profiles_with_incomplete_subsets"] == []


def test_unavailable_subset_leaves_minimality_unresolved() -> None:
    before, after = measurements()
    before[0]["status"] = "unavailable"
    result = classify_profiles(AXES, before, after, REFERENCE, KIND, "BREAKING")
    assert result["minimal_exact_profiles"] == []
    assert len(result["sufficient_profiles_with_incomplete_subsets"]) == 4
    assert all(
        profile["unobserved_subsets"] == 1
        for profile in result["sufficient_profiles_with_incomplete_subsets"]
    )


def test_matching_kind_with_different_operands_cannot_certify_exact_diagnostic() -> (
    None
):
    before, after = measurements()
    altered = next(row for row in after if row["flags"] == (True, False, True, False))
    altered["findings"][0]["new_value"] = "96"
    result = classify_profiles(AXES, before, after, REFERENCE, KIND, "BREAKING")
    assert ["new.DWARF", "old.DWARF"] not in result["minimal_exact_profiles"]


def test_rejected_evidence_contract_counts_as_measured_but_cannot_be_sufficient():
    before, after = measurements()
    rejected = next(row for row in after if row["flags"] == (True, False, True, False))
    rejected["status"] = "rejected-evidence-contract"
    result = classify_profiles(AXES, before, after, REFERENCE, KIND, "BREAKING")
    assert ["new.DWARF", "old.DWARF"] not in result["minimal_exact_profiles"]
    assert result["valid_pairs"] == 16
    assert result["sufficient_profiles_with_incomplete_subsets"] == []


def test_duplicate_profile_and_failed_reference_control_are_rejected() -> None:
    before, after = measurements()
    with pytest.raises(ValueError, match="duplicate comparison profile"):
        classify_profiles(
            AXES, [*before, before[0]], after, REFERENCE, KIND, "BREAKING"
        )
    anchor = next(row for row in before if row["flags"] == (False, True, False, True))
    anchor["findings"] = [FINDING]
    with pytest.raises(ValueError, match="reference must distinguish"):
        classify_profiles(AXES, before, after, REFERENCE, KIND, "BREAKING")


def test_sysv_two_build_inventory_covers_registered_classes() -> None:
    root = Path(__file__).resolve().parents[1]
    with (root / "formal/fixtures/c_abi_evidence_floor.csv").open() as stream:
        registry = dict(csv.reader(stream))
    inventory = json.loads(
        (root / "research/standard-space/two-build-evidence.json").read_text()
    )
    classes = inventory["classes"]
    assert {
        name: entry["native_inventory_floor"] for name, entry in classes.items()
    } == registry
    assert (
        Counter(entry["status"] for entry in classes.values())
        == inventory["count_by_status"]
    )
    contexts = inventory["external_context_traces"]
    assert set(contexts) == {
        name
        for name, entry in classes.items()
        if entry["status"] == "external_context_demonstrated"
    }
    for name, entry in classes.items():
        if name in contexts:
            assert (
                entry["contextual_fact"]
                and entry["receipt"] in inventory["receipt_sha256"]
            )
        assert entry["status"] in {
            "elf_only_sufficient",
            "artifact_matrix_measured",
            "external_context_demonstrated",
        }
        if entry["status"] == "artifact_matrix_measured":
            assert entry["receipt"] in inventory["receipt_sha256"]


def test_sysv_boundary_evidence_preserves_catalogue_and_measured_profiles() -> None:
    rows = audit()
    archived = [
        row for row in rows if row["native_fixture_floor"] != "fresh-native-probe"
    ]
    assert len(archived) == 186 and len(rows) == 206
    assert len({row["slot"] for row in rows}) == 30
    assert sum(row["checker_coverage"] == "conditional" for row in archived) == 38
    assert all(
        row["external_fact"]
        for row in archived
        if row["checker_coverage"] == "conditional"
    )
    by_name = {row["class"]: row for row in rows}
    assert by_name["c-declaration"]["condition_levels"] == "L1 | L2"
    assert by_name["cxx-declaration"]["condition_levels"] == "L2"
    assert by_name["virtual-base-offsets"]["condition_levels"] == "L0"
    assert by_name["virtual-diamond-offsets"]["condition_levels"] == "L1 | L2"
    assert (
        by_name["hidden-cross-dso-tls-destructor-order"]["condition_levels"] == "L4+L5"
    )
    for name in (
        "callee-saved-rbx",
        "stack-restoration",
        "mxcsr-control-state",
        "x87-control-state",
        "direction-flag-on-return",
    ):
        row = by_name[name]
        assert row["verdict_scope"] == row["condition_levels"] == "L0"
        assert row["checker_coverage"] == "binary"
    table = StringIO()
    write_table(table, rows)
    assert table.getvalue() == (RESEARCH / "sysv-boundary-evidence.csv").read_text(
        encoding="utf-8"
    )


def test_sysv_campaign_and_representative_tables() -> None:
    entries = obligations(audit())
    assert len({r["rule"] for r in entries}) == len(entries)
    assert {"H3×V4", "D2×S4", "L3×C1×C3"} <= {r["rule"] for r in entries}
    assert all(row["remaining"] and row["anchors"] for row in entries)
    assert len(entries) == 72
    assert Counter((r["model"], r["generator"], r["checker"]) for r in entries) == {
        ("mapped", "open", "open"): 65,
        ("proved", "proved", "tested"): 7,
    }
    for name, records in (
        ("obligations", entries),
        ("gpr", saved_gprs()),
        ("traits", trait_matrix()),
    ):
        table = StringIO()
        write_records(table, records)
        assert table.getvalue() == (RESEARCH / f"sysv-{name}.csv").read_text(
            encoding="utf-8"
        )


def test_summary_distinguishes_conditions_from_minima() -> None:
    totals = summary(audit())
    assert list(totals["lowest_listed_level"].values()) == [52, 39, 35, 23, 15, 0]
    assert sum(totals["condition_only"].values()) == 42
    assert totals["witnesses"] == 206
    assert totals["operations"] == 7 and totals["slots"] == 30
