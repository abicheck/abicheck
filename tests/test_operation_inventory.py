# SPDX-License-Identifier: Apache-2.0
"""Check the Linux operation inventory without compiling or judging anything."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from abiforge.checkers import operation_mapping
from abiforge.checkers.kind_catalog import kind_names
from abiforge.model.array_address import ADDRESS
from abiforge.model.c_abi_l2_inventory import OBLIGATIONS
from abiforge.model.linux_coverage_map import obligations
from abiforge.model.operation_inventory import OPERATIONS, PROBES, RELATED, STEPS
from abiforge.run.c_abi_l2 import FAMILIES
from abiforge.run.operation_inventory import inventory


def test_inventory_keeps_the_independent_denominators_and_open_work():
    report = json.loads(json.dumps(inventory()))
    assert report["status"] == "inventory-only"
    assert report["scope"] == ADDRESS.contract
    assert report["direction"] == "frozen-client-v1-to-provider-v2"
    linux = report["linux_obligations"]
    assert linux.keys() == obligations().keys()
    p0 = {key for key, row in linux.items() if row["origin"] == "p0"}
    assert len(p0) == 52
    assert len([key for key in p0 if "×" not in key]) == 40
    assert linux["R4×S4"]["origin"] == "screening"
    assert set(linux["R4×S4"]["sources"]) == {"R4", "S4"}
    assert linux["R4×S4"]["related_operator"] is None
    assert linux["R4×S4"]["candidate_campaigns"] == ["shared_runtime"]
    assert "layout_cpp17" in linux["A2"]["candidate_campaigns"]
    assert "pressure_payload_reordered" == linux["C3"]["related_operator"]
    assert not report["open"]["missing_campaigns"]
    assert not report["open"]["missing_operators"]
    assert {"A2", "A3", "A2×D1"} <= set(
        report["operations"][ADDRESS.operation]["linux_ids"]
    )
    assert "R4×S4" in report["operations"]["static-lifetime"]["linux_ids"]
    assert "R4×S4" in report["operations"]["symbol-resolution"]["linux_ids"]
    linked = {label for op in OPERATIONS.values() for label in op.linux_ids}
    assert set(report["open"]["unlinked_linux_ids"]) == linux.keys() - linked
    # One C ABI owner survives a many-to-many operation crosswalk.
    families = [
        f for group in report["c_abi_groups"].values() for f in group["families"]
    ]
    assert len(families) == len(set(families))
    assert set(families) == FAMILIES.keys()
    linked_c = {family for op in OPERATIONS.values() for family in op.c_families}
    assert set(report["open"]["unlinked_c_families"]) == FAMILIES.keys() - linked_c
    for group, original in OBLIGATIONS.items():
        assert report["c_abi_groups"][group]["pending"] == list(original.pending)


def test_candidate_loss_does_not_shrink_domain(monkeypatch):
    from abiforge.run.operation_inventory import OP_BY_NAME

    before = inventory()
    monkeypatch.delitem(OP_BY_NAME, RELATED["C3"])
    monkeypatch.delitem(PROBES, "shared_runtime")
    after = inventory()
    assert before["linux_obligations"].keys() == after["linux_obligations"].keys()
    assert after["open"]["missing_operators"] == ["C3"]
    assert set(after["open"]["missing_campaigns"]) == {"R4×S4", "D2×S4"}


def test_detector_loss_changes_only_checker_associations(monkeypatch):
    report = inventory()
    checker = report.pop("checker")
    mapped = checker["candidate_operations"]
    unclassified = set(checker["unclassified"])
    assert not checker["missing_kinds"]
    groups = ("breaking_kinds_without_rule", "breaking_kinds_of_other_profiles")
    classified = {k for g in groups for kinds in checker[g].values() for k in kinds}
    for rules in checker["steps"].values():
        for kinds in rules.values():
            classified |= {*kinds["breaking"], *kinds["other"]}
    assert mapped.keys() <= classified
    assert not unclassified & classified
    assert unclassified | classified == set(kind_names())
    assert set(mapped["CALLING_CONVENTION_CHANGED"]) == {
        "argument-transport",
        "return-transport",
    }
    removed = "TYPE_SIZE_CHANGED"
    monkeypatch.setattr(
        operation_mapping, "kind_names", lambda: set(kind_names()) - {removed}
    )
    changed = inventory()
    assert changed.pop("checker")["missing_kinds"] == [removed]
    assert changed == report


@pytest.mark.parametrize(
    "field,values",
    [
        ("linux_ids", ("A2", "A2")),
        ("linux_ids", ("A2", "A999")),
        ("c_families", ("missing-family",)),
    ],
)
def test_bad_crosswalk_fails_closed(monkeypatch, field, values):
    op = OPERATIONS[ADDRESS.operation]
    monkeypatch.setitem(OPERATIONS, ADDRESS.operation, replace(op, **{field: values}))
    with pytest.raises(ValueError, match="unknown or repeated reference"):
        inventory()


@pytest.mark.parametrize("rules", [("S3",), ("S3", "D3", "L1"), ("S3", "D9")])
def test_steps_that_do_not_partition_the_rules_fail_closed(monkeypatch, rules):
    step = STEPS["load-image"]
    monkeypatch.setitem(STEPS, "load-image", replace(step, rules=rules))
    with pytest.raises(ValueError, match="do not partition"):
        inventory()
