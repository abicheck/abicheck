"""Compiler correspondence and directed checker findings for the Lean matrix."""

import platform
import shutil
from collections import Counter

import pytest

from abiforge.model.single_factor_modern import MODERN_HEADERS, MONOTONE_CLIENT_EDITS
from formal.experiments.modern_client_matrix import audit_schedules, replay, scenarios


def test_schedule_audit_rejects_a_changed_checker_observation():
    edit = MODERN_HEADERS[0]

    def schedule(reduced):
        return [
            dict(
                edition=edit.since,
                edit=edit.name,
                rule=edit.grammar,
                old=old,
                new=new,
                client=client,
                accepts_old=before,
                accepts_new=after,
                producer="g++",
                backend="castxml",
                header_findings=[],
            )
            for old, new, client, before, after in scenarios(reduced, False)
        ]

    full, compact = schedule(False), schedule(True)
    receipt = audit_schedules(full, compact, edits=(edit,))
    assert (receipt["reference"], receipt["retained"]) == (8, 5)
    assert receipt["editions"]["c++14"]["verified_heads"] == [edit.grammar]
    assert receipt["editions"]["c++14"]["reduced_heads"] == [edit.grammar]
    compact[0]["header_findings"] = [["concept_tightened", "unrelated"]]
    with pytest.raises(ValueError, match="Retained observations changed"):
        audit_schedules(full, compact, edits=(edit,))


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_certified_modern_client_selection_matches_checker(tmp_path, backend):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        pytest.skip("requires Linux x86-64")
    if missing := [
        tool for tool in ("g++", "clang++", backend) if not shutil.which(tool)
    ]:
        pytest.skip(f"requires {', '.join(missing)}")
    rows = list(replay(tmp_path, "g++", backend, reduced=True))
    assert Counter(row["rule"] for row in rows) == {
        edit.grammar: 1 if edit.compatible else 5 for edit in MODERN_HEADERS
    }
    assert {
        (row["rule"], row["old"], row["new"]) for row in rows if row["attributed"]
    } == {
        (edit.grammar, old, new)
        for edit in MODERN_HEADERS
        if not edit.compatible
        for old, new in (
            ((0, 1),) if edit.name in MONOTONE_CLIENT_EDITS else ((0, 1), (1, 0))
        )
    }
    assert not any(
        row["accepts_old"] and row["accepts_new"] and row["attributed"] for row in rows
    )
    for row in rows:
        if row["rule"] == "concept-name" and row["old"] != row["new"]:
            names = ("Public", "Replacement")
            assert row["header_findings"] == [
                ["concept_added", names[row["new"]]],
                ["concept_removed", names[row["old"]]],
            ]
            assert row["header_verdict"] == "API_BREAK"
    for rule, symbol in (
        ("template-head", "Public"),
        ("type-constraint", "public_value"),
    ):
        for old, new, kind in (
            (0, 1, "concept_tightened"),
            (1, 0, "concept_constraint_changed"),
        ):
            assert {
                tuple(finding)
                for row in rows
                if row["rule"] == rule and (row["old"], row["new"]) == (old, new)
                for finding in row["header_findings"]
            } == {(kind, symbol)}
