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
from abiforge.model.edit_names import edited_names, mentioned_names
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
    # The Lean rows model an ELF library, whatever this host builds.
    return default_config(seed.lang, GCC).with_(
        evidence="headers", stripped=True, platform=("linux", "elf")
    )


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
    assert "non-observable" in goal.why_not({**good, "cell": "non-observable"}, lean)


def test_only_a_listed_edit_may_hide_its_break(monkeypatch: pytest.MonkeyPatch) -> None:
    """A break by rule that no run shows needs a reason of the platform."""
    row = next(r for r in goal.lean_rows() if r.old_client == "breaks")
    unseen = {
        "edit": row.edit,
        "digest": goal.digest(OP_BY_NAME[row.edit]),
        "cell": "non-observable",
        "detail": "",
        "old_client": "keeps",
        "rebuilt": row.rebuilt,
    }
    assert goal.why_not(unseen, [row])
    monkeypatch.setitem(goal.HIDDEN, row.edit, "the register holds both widths")
    assert goal.why_not(unseen, [row]) == ""
    assert goal.why_not({**unseen, "rebuilt": "?"}, [row])


def test_a_hidden_edit_has_a_reason_and_a_row() -> None:
    edits = {r.edit for r in goal.lean_rows() if r.old_client == "breaks"}
    assert set(goal.HIDDEN) <= edits
    assert all(goal.HIDDEN.values())


def test_every_client_uses_what_its_edit_changes() -> None:
    """Without it the client keeps and is accepted whatever the edit does."""
    edits = {r.edit for r in goal.lean_rows()}
    problems = {edit: goal.unused(OP_BY_NAME[edit]) for edit in edits}
    assert {edit: p for edit, p in problems.items() if p} == {}


@pytest.mark.parametrize(
    "edit",
    [
        "typedef_respelled_as_alias",
        "override_specifier_removed",
        "typedef_retargeted_same_size",
        "handle_typedef_retargeted",
        "ctor_dropped",
        "called_parameter_retyped",
        "union_alternative_renamed",
        "tmpl_function_param_added",
        "symbol_moved_version_node_keeping_alias",
    ],
)
def test_a_client_of_something_else_is_named(
    edit: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    op = OP_BY_NAME[edit]
    assert goal.unused(op) == ""
    monkeypatch.setitem(
        goal.CONSUMERS, goal.seed_of(op).name, {"c": "int main(void) { return 0; }"}
    )
    assert "no client names any of" in goal.unused(op)
    row = {"edit": edit, "digest": goal.digest(op), "cell": "agree", "detail": ""}
    assert "no client names any of" in goal.why_not(row)


@pytest.mark.parametrize(
    ("old", "new", "names"),
    [
        # A function and its parameter: only the function can be named.
        ("int f(int v); int g(int w);", "int f(long v); int g(int w);", {"f"}),
        # A member function is reached by its name, a field through the class.
        ("struct S { int m(int v); int k; };", "struct S { int m(); int k; };", {"m"}),
        (
            "struct S { int m(int v); int k; };",
            "struct S { int m(int v); long k; };",
            {"S", "k"},
        ),
        # A virtual function also through a class that overrides it.
        ("struct S { virtual int m(); };", "struct S { int m(); };", {"S", "m"}),
        # A type is used through what is declared with it, typedefs included.
        (
            "struct S { int a; }; typedef S *H; H make(); int other();",
            "struct S { long a; }; typedef S *H; H make(); int other();",
            {"S", "a", "H", "make"},
        ),
        # A body is reached through its function, not through what it calls.
        (
            "int f(int v); inline int g(int v) { return f(v); }",
            "int f(int v); inline int g(int v) { return f(v) + 1; }",
            {"g"},
        ),
        # An addition: its class, or its neighbours.
        ("struct S { int a; };", "struct S { int a; int m(); };", {"S"}),
        ("int f();", "int f(); int g();", {"f"}),
        # What a neighbour's body names is no neighbour.
        (
            "int f(int v) { return v; }",
            "int f(int v) { return v; } int g(int v);",
            {"f"},
        ),
        ("", "int g();", set()),
        ("int f(); /* one */", "int f(); /* two */", {"f"}),
    ],
)
def test_the_names_of_an_edit(old: str, new: str, names: set[str]) -> None:
    assert edited_names([(old, new)]) == names


@pytest.mark.parametrize(
    ("client", "mentions"),
    [
        # A variable of the client shares its name with a member of the library.
        ("int main() { int r = 0; return r; }", False),
        ("int main() { Calc r; }", False),
        ("int main() { const char *r = text(); }", False),
        ("void cb(int r) { use(r + 1); }", False),
        ("int main() { int r = calc.r(); }", True),
        ("int main() { int r = calc->r; }", True),
        ("int main() { auto r = &Calc::r; }", True),
        ("int main() { return 2 * r; }", True),
        ("int main() { return r(1); }", True),
    ],
)
def test_a_variable_of_the_client_mentions_no_member(
    client: str, mentions: bool
) -> None:
    assert ("r" in mentioned_names(client)) == mentions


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


@pytest.mark.parametrize("step", ["a", "b"])
def test_every_held_out_edit_has_a_class_or_a_reason(step: str) -> None:
    labels = {(r["construct"], r["edit"]) for r in _survey("labels.csv")}
    seen = {(r["construct"], r["edit"]) for r in _survey(f"held-out/edits-{step}.csv")}
    assert seen and seen <= labels


def test_every_construct_of_the_languages_has_classes_or_a_reason() -> None:
    rows = _survey("constructs.csv")
    known = set(goal.classes())
    for row in rows:
        assert set(row["classes"].split()) <= known, row["construct"]
        assert row["classes"] or row["reason"], row["construct"]
    with (goal.ROOT / "research/standard-space/single-factors/grammar.csv").open(
        encoding="utf-8", newline=""
    ) as f:
        grammar = {next(iter(r.values())) for r in csv.DictReader(f)}
    assert grammar <= {r["construct"] for r in rows if r["source"] == "grammar"}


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
