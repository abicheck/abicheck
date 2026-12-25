"""The API goal: the matrix of edit classes and its three tracks.

``abiforge.goal`` joins the edit model, the operators, the Lean rows, the
release survey and the measured receipt. These tests hold the joins to each
other without a compiler; ``python -m abiforge.run.api_goal measure`` is what
writes the receipt they read.
"""

from __future__ import annotations

import csv
from collections import Counter
from dataclasses import replace

import pytest

from abiforge import goal
from abiforge.model.api_basis import FAMILIES
from abiforge.model.config import Toolchain, default_config
from abiforge.operators import OP_BY_NAME

GCC = Toolchain("gcc", 13, "gcc", "g++")
SURVEY = goal.WEIGHTS.parent

#: Classes a track does not cover yet. A class leaves this list when it is
#: covered and never returns: the goal is three empty sets.
OPEN: dict[str, frozenset[str]] = {
    "generator": frozenset(),
    "lean": frozenset(),
    "checker": frozenset(),
}


def _config(row: goal.LeanRow):
    op = OP_BY_NAME[row.edit]
    seed = goal.seed_of(op)
    return default_config(seed.lang, GCC).with_(evidence="headers", stripped=True)


@pytest.mark.parametrize("track", goal.TRACKS)
def test_a_track_covers_every_class_but_the_open_ones(track: str) -> None:
    assert set(goal.gaps(track)) == OPEN[track]


def test_a_lean_row_names_an_operator_of_its_class() -> None:
    rows = goal.lean_rows()
    assert len(rows) == len({(r.cls, r.edit) for r in rows})
    for row in rows:
        assert row.edit in OP_BY_NAME, row
        assert row.cls in OP_BY_NAME[row.edit].edit_classes, row


def test_an_operator_expects_what_lean_computed() -> None:
    conflicts = [
        goal.conflict(OP_BY_NAME[r.edit], r, _config(r)) for r in goal.lean_rows()
    ]
    assert [c for c in conflicts if c] == []


def test_a_ceiling_above_the_outcomes_is_stated_not_missing() -> None:
    """keeps/rejects is a source break; BREAKING needs the edit to say for whom."""
    row = next(r for r in goal.lean_rows() if r.edit == "union_dropped")
    op, config = OP_BY_NAME[row.edit], _config(row)
    assert (row.old_client, row.rebuilt) == ("keeps", "rejects")
    assert goal.conflict(op, row, config) == ""
    assert goal.conflict(replace(op, verdict_max=None), row, config)
    assert goal.conflict(replace(op, verdict_max="BREAKING"), row, config) == ""
    assert goal.conflict(replace(op, verdict_min="BREAKING"), row, config)


def test_every_basis_edit_states_the_outcomes_lean_computes() -> None:
    computed = {(r.cls, r.edit): (r.old_client, r.rebuilt) for r in goal.lean_rows()}
    stated = {
        (cls, e.name): (e.old_client, e.rebuilt)
        for family in FAMILIES
        for e in family.edits
        for cls in e.classes
    }
    assert {k: computed.get(k) for k in stated} == stated


def test_every_fixture_is_edited_and_every_edit_changes_text() -> None:
    for family in FAMILIES:
        assert {e.fixture for e in family.edits} == set(family.fixtures), family.seed
        for e in family.edits:
            f = family.fixtures[e.fixture]
            assert (e.header, e.source) != (f.header, f.source), e.name


def test_the_receipt_measures_every_lean_row_on_both_backends() -> None:
    measured = Counter((r["edit"], r["backend"]) for r in goal.receipt())
    assert set(measured) == {
        (r.edit, backend) for r in goal.lean_rows() for backend in goal.BACKENDS
    }
    assert set(measured.values()) == {1}


def test_an_outcome_mismatch_is_named() -> None:
    row = goal.lean_rows()[0]
    good = {
        "edit": row.edit,
        "digest": goal.digest(OP_BY_NAME[row.edit]),
        "cell": "agree",
        "detail": "",
        "old_client": row.old_client,
        "rebuilt": row.rebuilt,
    }
    lean = [row]
    other = {"keeps": "breaks", "breaks": "keeps"}[row.old_client]
    assert goal.why_not(good, lean) == ""
    assert "old client" in goal.why_not({**good, "old_client": other}, lean)
    assert "rebuilt" in goal.why_not({**good, "rebuilt": "?"}, lean)
    assert "changed since" in goal.why_not({**good, "digest": "?"}, lean)
    assert "false-clean" in goal.why_not({**good, "cell": "false-clean"}, lean)
    assert goal.why_not(good, []) == "no Lean row"


def _survey(name: str) -> list[dict[str, str]]:
    with (SURVEY / name).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_every_observed_edit_has_a_class_or_a_reason() -> None:
    labels = {(r["construct"], r["edit"]): r for r in _survey("labels.csv")}
    assert set(labels) == {(r["construct"], r["edit"]) for r in _survey("edits.csv")}
    known = set(goal.classes())
    for label, row in labels.items():
        assert set(row["classes"].split()) <= known, label
        assert bool(row["classes"]) != bool(row["reason"]), label


def test_a_weight_is_at_least_that_of_every_label_of_the_class() -> None:
    libraries = {
        (r["construct"], r["edit"]): int(r["libraries"]) for r in _survey("edits.csv")
    }
    lower: Counter[str] = Counter()
    for r in _survey("labels.csv"):
        for cls in r["classes"].split():
            lower[cls] = max(lower[cls], libraries[r["construct"], r["edit"]])
    weights = {r["class"]: int(r["libraries"]) for r in _survey("classes.csv")}
    assert set(weights) == set(lower)
    assert all(weights[c] >= n for c, n in lower.items())
