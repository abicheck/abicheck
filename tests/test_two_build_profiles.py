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
    assert len(archived) == 186 and len(rows) == 208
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
    assert {"H3×V4", "D2×S4", "L3×C1×C3", "I1×L1×C1"} <= {r["rule"] for r in entries}
    family = [row for row in entries if row["kind"] == "family"]
    assert all(row["diagnostic"] not in ("", "unknown") for row in family)
    assert sum(row["diagnostic"].startswith("contextual:") for row in family) == 5
    assert all(row["remaining"] and row["anchors"] for row in entries)
    assert Counter(r["kind"] for r in entries) == {
        "family": 52,
        "interaction": 169,
        "fragment": 13,
    }
    assert Counter((r["model"], r["generator"], r["checker"]) for r in entries) == {
        ("mapped", "open", "open"): 221,
        ("proved", "proved", "tested"): 13,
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
    assert list(totals["lowest_listed_level"].values()) == [54, 39, 35, 23, 15, 0]
    assert sum(totals["condition_only"].values()) == 42
    assert totals["witnesses"] == 208
    assert totals["operations"] == 7 and totals["slots"] == 30

    assert totals["inventory_classes"] == 186
    assert totals["supplemental_witnesses"] == 22
    assert totals["proofs_by_kind"]["fragment"]["generator_proved"] == 13
    assert totals["proofs_by_kind"]["interaction"]["model_proved"] == 0
    assert totals["proofs_by_kind"]["family"]["checker_tested"] == 0
    assert totals["distinct_family_pairs"] == {"nominated": 100, "unclassified": 1226}


def test_pair_screen_has_no_silent_exclusions():
    from abiforge.run.sysv_catalog import pair_screen

    rows = obligations(audit())
    pairs = pair_screen(rows)
    assert len({frozenset((r["left"], r["right"])) for r in pairs}) == 52 * 51 // 2
    links = {name for row in pairs for name in row["ledger_rows"].split()}
    assert links == {
        r["rule"]
        for r in rows
        if r["kind"] == "interaction" and r["rule"].count("×") == 1
    }
    assert {"P5×P6", "P6×K2", "R2×C2", "S2×D3"} <= links


def test_classification_separates_scenarios_from_classes():
    from abiforge.run.sysv_catalog import catalog_counts

    with (RESEARCH / "sysv-change-classes.csv").open(encoding="utf-8") as stream:
        classes = list(csv.DictReader(stream))
    rows = audit()
    counts = catalog_counts(classes, rows)
    assert sum(counts.values()) == len(classes) < len(rows)
    assert all(counts[k] > 0 for k in ("abi", "behavior", "protocol"))
    with pytest.raises(ValueError, match="unmatched witnesses"):
        catalog_counts(classes, rows + [{"class": "unknown-scenario"}])
    with pytest.raises(ValueError, match="duplicate candidate"):
        catalog_counts([*classes, classes[0]], rows)


def test_pinned_profile_records_loaded_dependencies():
    receipt = json.loads((RESEARCH / "sysv-profile.json").read_text(encoding="utf-8"))
    profiles = receipt["profiles"]
    assert set(profiles) == {"gcc", "clang"}
    assert set(receipt["caller/provider"]) == {
        f"{a}/{b}" for a, b in product(profiles, repeat=2)
    }
    for pair, row in receipt["caller/provider"].items():
        assert row["provider_gxx_abi"] == (1019 if pair.endswith("/gcc") else 1002)
        assert row["glibc"] == "2.41"
        assert {
            "libc.so.6",
            "libgcc_s.so.1",
            "libstdc++.so.6",
            "ld-linux-x86-64.so.2",
        } <= row["runtime"].keys()
        for obj in row["runtime"].values():
            assert len(bytes.fromhex(obj["sha256"])) == 32


def test_return_combinations_partition_the_lean_reports():
    from abiforge.run.sysv_catalog import return_combinations
    from tests._joint_return import outside_loss

    rows = return_combinations()
    table = StringIO()
    write_records(table, rows)
    assert table.getvalue() == (RESEARCH / "sysv-return-combinations.csv").read_text(
        encoding="utf-8"
    )
    assert len(rows) == 64
    assert sum(int(row["mask_pairs"]) for row in rows) == 2048**2
    assert sum(int(row["reports"]) for row in rows) == 4094
    ledger = {entry["rule"]: entry for entry in obligations(audit())}
    for row in rows:
        support, spare = int(row["support"]), int(row["outside_bit"])
        assert spare & support == 0
        assert spare.bit_count() == int(support != 2047)
        if spare:
            assert outside_loss(int(row["example_mask"])) == spare
        if "×" in row["new_losses"]:
            entry = ledger[row["new_losses"]]
            assert entry["kind"] == "interaction"
            assert row["lean"] in entry["theorem"]
            assert row["native"] in entry["native"]
            assert entry["diagnostic"] == row["diagnostic"]
            assert entry["checker"] == "open"
    # Independently group the rendered operands of both Lean tables.
    groups = {
        "RSP": "P2",
        "direction flag (DF)": "P3",
        "MXCSR control bits": "P4",
        "x87 control word": "P5",
        "x87 mode after MMX": "P6",
    }
    outcomes = set()
    for name in ("return", "partial"):
        text = (
            RESEARCH.parents[1] / "formal/fixtures" / f"sysv_joint_{name}.tsv"
        ).read_text(encoding="utf-8")
        for line in text.splitlines()[1:]:
            _, _, _, old, new, _ = line.split("\t")
            outcomes.add((old, new))
    counts = Counter(["none"])
    for _, new in outcomes:
        selected = {groups.get(label, "P1") for label in new.split(", ")}
        counts["×".join(sorted(selected))] += 1
    assert counts == {row["new_losses"]: int(row["reports"]) for row in rows}


def test_side_profiles_preserve_alternatives_and_missing_data():
    from abiforge.run.sysv_boundary_audit import _LEVEL
    from abiforge.run.sysv_catalog import side_profiles

    witnesses = audit()
    rows = side_profiles(witnesses, _LEVEL)
    table = StringIO()
    write_records(table, rows)
    assert table.getvalue() == (RESEARCH / "sysv-side-profiles.csv").read_text(
        encoding="utf-8"
    )
    assert {r["witness"] for r in rows} == {r["class"] for r in witnesses}
    missing = [r for r in rows if r["route"] == "unmeasured"]
    assert len(missing) == 38
    assert all(
        r["external_fact"] and r["old"] == r["new"] == "unknown" for r in missing
    )
    mixed = [r for r in rows if r["old_level"] != r["new_level"]]
    assert len({r["witness"] for r in mixed}) == 34
    assert Counter((r["old_level"], r["new_level"]) for r in mixed) == {
        ("L1", "L2"): 33,
        ("L2", "L1"): 33,
    }
    assert all("elf" in r["old"] and "elf" in r["new"] for r in mixed)


def test_amd64_clauses_distinguish_rules_and_examples():
    from abiforge.run.sysv_spec_audit import audit as audit_clauses

    with (RESEARCH / "sysv-amd64-clauses.csv").open(encoding="utf-8") as f:
        clauses = list(csv.DictReader(f))
    index = audit_clauses(clauses)
    assert index["source_verified"] is False
    assert index["clauses"] == 204
    assert index["by_force"]["rule"] == {"open": 34, "mapped": 74, "excluded": 12}
    assert len(index["open"]) == 81
    assert not index["unregistered_compositions"]
    with pytest.raises(ValueError, match="unexpected revision"):
        audit_clauses(clauses, b"wrong edition")
    with pytest.raises(ValueError, match="missing rule"):
        audit_clauses([{**clauses[0], "status": "mapped", "rule": ""}])
    with pytest.raises(ValueError, match="unknown family"):
        audit_clauses([{**clauses[0], "rule": "P1×UNMAPPED"}])


def test_itanium_construction_partition_and_links():
    from abiforge.run.sysv_spec_audit import audit as audit_clauses

    with (RESEARCH / "sysv-itanium-clauses.csv").open(encoding="utf-8") as f:
        clauses = list(csv.DictReader(f))
    index = audit_clauses(clauses, itanium=True)
    assert index["clauses"] == 31
    assert index["by_force"]["rule"] == {"mapped": 13, "open": 15}
    assert len(index["open"]) == 18
    assert not index["unregistered_compositions"]
    ledger = {r["rule"]: r for r in obligations(audit())}
    for clause in clauses:
        entry = ledger[clause["rule"]]
        assert clause["clause"] in entry["anchors"]
        assert entry["generator"] == entry["checker"] == "open"
    with pytest.raises(ValueError, match="gap"):
        audit_clauses(clauses[1:], itanium=True)
    with pytest.raises(ValueError, match="overlapping"):
        audit_clauses([*clauses, {**clauses[-1], "clause": "extra"}], itanium=True)
    with pytest.raises(ValueError, match="invalid source span"):
        audit_clauses([{**clauses[0], "first_line": "1813"}], itanium=True)
    with pytest.raises(ValueError, match="digest mismatch"):
        audit_clauses([{**clauses[0], "digest": "wrong"}], itanium=True)
