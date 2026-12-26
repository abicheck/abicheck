"""Two edits in one release: the relation, the pairs and their three tracks.

``abiforge.pairs`` joins the relation of ``abiforge.model.edit_pairs``, the edits
of ``abiforge.model.pairs``, the outcomes Lean computed and the measured receipt.
These tests hold the joins to each other without a compiler;
``python -m abiforge.run.api_pairs measure`` writes the receipt they read.
"""

from __future__ import annotations

import csv
from dataclasses import replace

import pytest

from abiforge import goal, pairs
from abiforge.model import edit_pairs
from abiforge.model.finding import Finding
from abiforge.model.pairs.base import BASE
from abiforge.model.pairs.edits import EDITS, together
from abiforge.model.pairs.meeting import meets
from abiforge.model.pairs.release import Gone, header
from abiforge.model.pairs.shows import QUIET, SHOWS, hidden

BY_NAME = {e.name: e for e in EDITS}

#: What each track covers at least: pairs of classes, and their share of the
#: weight. A number goes up when more pairs are covered and never down.
REACHED = {
    "generator": (13_601, 0.8565),
    "lean": (13_601, 0.8565),
    "checker": (4_663, 0.7916),
}


# --- the relation ------------------------------------------------------------


def test_every_name_of_the_relation_is_a_class() -> None:
    known = set(goal.classes())
    assert edit_pairs.INERT <= known
    assert set(edit_pairs.ADDITIONS) <= known
    withdrawn = {
        f"{construct}/{name}"
        for construct, kinds in edit_pairs._WITHDRAWN.items()
        for names in kinds.values()
        for name in names.split()
    }
    assert withdrawn <= known
    assert set(edit_pairs._CLASS_ALTERS) <= known


def test_every_class_alters_a_use_or_is_inert() -> None:
    silent = {c for c in goal.classes() if not edit_pairs.alters(c)}
    assert silent == edit_pairs.INERT
    forms = {f for c in goal.classes() for f in edit_pairs.alters(c)}
    assert forms == set(edit_pairs.USES)


#: Pairs a library made on one name that are not on one declaration.
TWO_DECLARATIONS = {
    ("method/noexcept_added", "special_member/ctor_noexcept_change"): "a "
    "constructor and a member function of one class template",
}


def test_the_survey_saw_no_pair_the_relation_denies() -> None:
    """Two edits of one declaration interact, unless one only adds, or changes
    nothing a client can observe. The survey knows nothing of the relation."""
    with (pairs.TOGETHER.parent / "same_declaration.csv").open(newline="") as f:
        seen = [(r["first"], r["second"]) for r in csv.DictReader(f)]
    assert len(seen) > 500
    exempt = edit_pairs.INERT | set(edit_pairs.ADDITIONS)
    denied = {
        pair
        for pair in seen
        if not edit_pairs.interact(*pair) and not exempt & set(pair)
    }
    assert denied == set(TWO_DECLARATIONS)


@pytest.mark.parametrize(
    ("a", "b", "answer"),
    [
        # One layout; a type and the function that takes it; one overload set.
        ("struct/retype_grows", "struct/insert_middle_shifts", True),
        ("struct/retype_grows", "function/param_added", True),
        ("method/const_added", "method/overload_removed", True),
        # A name that goes and one that can be found for it.
        ("struct/record_removed", "typedef/typedef_added", True),
        ("function/function_renamed", "header_constant/macro_added", True),
        # An addition beside an edit it cannot stand in for, or another one.
        ("struct/retype_grows", "typedef/typedef_added", False),
        ("function/function_added", "typedef/typedef_added", False),
        # Nothing a client writes reads both.
        ("struct/member_rename", "enum/enumerator_value_changed", False),
        ("method/param_renamed", "method/param_retyped", False),
    ],
)
def test_the_relation(a: str, b: str, answer: bool) -> None:
    assert edit_pairs.interact(a, b) is answer
    assert edit_pairs.interact(b, a) is answer


# --- the edits ---------------------------------------------------------------


def test_every_edit_has_classes_and_a_way_to_be_shown() -> None:
    known = set(goal.classes())
    assert len(BY_NAME) == len(EDITS)
    assert set(SHOWS) | set(QUIET) == set(BY_NAME)
    assert not set(SHOWS) & set(QUIET)
    for edit in EDITS:
        assert edit.classes and set(edit.classes) <= known, edit.name
        assert not edit.after or edit.after in BY_NAME, edit.name


def test_every_edit_changes_a_declaration_or_a_definition() -> None:
    before = header(BASE)
    unchanged = {e.name for e in EDITS if header(pairs.release_of((e.name,))) == before}
    # What a mutable object starts with is in no header.
    assert unchanged == {"object_value_changed"}


def test_a_pair_holds_both_edits() -> None:
    """Not one that overwrites the other, nor one whose declaration is gone."""
    for first, second in (
        ("array_grown", "array_left_gap"),
        ("head_removed", "member_shrunk"),
        ("enum_enumerator_value_changed", "enum_enumerator_removed"),
    ):
        with pytest.raises(Gone):
            together(BY_NAME[first], BY_NAME[second])
    both = header(together(BY_NAME["head_removed"], BY_NAME["member_grown"]))
    assert "int id;" not in both and "long count;" in both


@pytest.mark.parametrize(
    ("a", "b", "answer"),
    [
        ("head_removed", "call_param_retyped", True),
        ("cell_member_grown", "virtual_retyped", True),
        ("spare_removed", "typedef_added_for_record", True),
        ("typedef_added", "macro_added", False),
        ("nested_added", "macro_retyped", False),
    ],
)
def test_two_edits_meet_in_the_declarations(a: str, b: str, answer: bool) -> None:
    assert meets(BY_NAME[a], BY_NAME[b]) is answer
    assert meets(BY_NAME[b], BY_NAME[a]) is answer


def _found(kind: str, symbol: str, **more: str) -> Finding:
    return Finding(kind, symbol, **more)


def test_a_report_must_name_each_edit() -> None:
    pair = ("head_removed", "member_grown")
    gone = _found("TYPE_FIELD_REMOVED", "PcRec", field_name="id")
    grown = _found("TYPE_FIELD_TYPE_CHANGED", "PcRec", field_name="count")
    assert hidden(pair, [gone, grown]) == ()
    assert hidden(pair, [gone]) == ("member_grown",)
    # The right kind on another member, or the member under another kind.
    other = _found("TYPE_FIELD_TYPE_CHANGED", "PcRec", field_name="counter")
    moved = _found("TYPE_FIELD_OFFSET_CHANGED", "PcRec", field_name="count")
    assert hidden(pair, [gone, other, moved]) == ("member_grown",)
    assert hidden(("function_added",), [_found("FUNC_ADDED", "pc_fresh_two")])


# --- Lean --------------------------------------------------------------------


def test_lean_computes_the_edits_the_generator_makes() -> None:
    with pairs.LEAN_ROWS.open(newline="") as f:
        rows = list(csv.DictReader(f))
    assert [r["edit"] for r in rows] == [e.name for e in EDITS]
    assert [len(r["with_later"]) for r in rows] == [*reversed(range(len(EDITS)))]
    computed = pairs.lean()
    assert {(e.name,) for e in EDITS} <= set(computed)
    cells = {c for found in pairs.cells().values() for c in found}
    assert cells <= set(computed)


def test_a_pair_is_the_worse_of_its_edits_but_for_the_listed_kinds() -> None:
    """``Composition.independent_edits`` allows another outcome only where a use
    depends on both. Harm that neither edit does alone is one such, cancellation
    the other; both occur, and both are measured whatever they weigh."""
    computed = pairs.lean()
    planned = set(pairs.plan())
    harm, undone = set(), set()
    for cell in {c for found in pairs.cells().values() for c in found}:
        x, y = (computed[(name,)] for name in cell)
        joined = pairs.worse(x, y)
        if computed[cell] != joined:
            (undone if pairs.milder(computed[cell], joined) else harm).add(cell)
    assert ("cell_tail_filled", "cell_gap_filled") in harm
    assert {
        ("member_renamed", "macro_added_for_member"),
        ("middle_inserted", "array_shrunk"),
        ("member_operator_removed", "operator_added_catching"),
    } <= undone
    assert harm | undone <= planned


# --- the receipt -------------------------------------------------------------


def _row(cell: tuple[str, ...], outcome: str, verdict: str, *lost: str) -> pairs.Row:
    old, rebuilt = outcome.split("/")
    return pairs.Row(cell, "clang", pairs.digest(cell), old, rebuilt, verdict, lost)


@pytest.mark.parametrize(
    ("outcome", "verdict", "alone", "problem"),
    [
        ("breaks/accepts", "BREAKING", ("breaks/accepts", "BREAKING"), ""),
        ("breaks/accepts", "API_BREAK", ("breaks/accepts", "BREAKING"), "milder"),
        ("keeps/rejects", "COMPATIBLE", ("keeps/rejects", "API_BREAK"), "milder"),
        # Milder than an edit alone, and no client shows a cancellation.
        ("keeps/accepts", "COMPATIBLE", ("keeps/accepts", "API_BREAK"), "alone"),
        ("keeps/accepts", "COMPATIBLE", ("keeps/rejects", "API_BREAK"), ""),
        ("keeps/accepts", "BREAKING", ("keeps/accepts", "COMPATIBLE"), "stricter"),
        # Harm that neither edit does alone.
        ("breaks/accepts", "BREAKING", ("keeps/accepts", "COMPATIBLE"), ""),
    ],
)
def test_the_verdict_of_a_pair(
    outcome: str, verdict: str, alone: tuple[str, str], problem: str
) -> None:
    pair = _row(("head_removed", "member_grown"), outcome, verdict)
    singles = [
        _row(("head_removed",), *alone),
        _row(("member_grown",), "keeps/accepts", "NO_CHANGE"),
    ]
    found = pairs.verdict_problem(pair, singles)
    assert (problem in found) if problem else not found


def test_a_cell_passes_only_when_every_part_holds() -> None:
    cell = ("head_removed", "member_grown")
    good = {
        (r.cell, "clang"): r
        for r in (
            _row(cell, "breaks/rejects", "BREAKING"),
            _row(cell[:1], "breaks/rejects", "BREAKING"),
            _row(cell[1:], "breaks/accepts", "BREAKING"),
        )
    }
    pair = good[cell, "clang"]

    def problem(**changes: object) -> str:
        return pairs.why_not(
            cell, "clang", {**good, (cell, "clang"): replace(pair, **changes)}
        )

    assert problem() == ""
    assert "not measured" in pairs.why_not(cell, "castxml", good)
    assert "changed since" in problem(digest="?")
    assert "Lean breaks/rejects" in problem(rebuilt="accepts")
    assert "member_grown" in problem(hidden=("member_grown",))
    assert "milder" in problem(verdict="API_BREAK")


@pytest.mark.repo_scan
def test_no_measured_pair_fails() -> None:
    """Every cell of the receipt passes on both backends, digest included."""
    rows = pairs.read_receipt()
    problems = {
        cell: problem
        for cell in pairs._failed()
        if (
            problem := next(
                filter(None, (pairs.why_not(cell, b, rows) for b in pairs.BACKENDS))
            )
        )
    }
    assert problems == {}


@pytest.mark.repo_scan
@pytest.mark.parametrize("track", pairs.TRACKS)
def test_a_track_loses_no_pair(track: str) -> None:
    share, count = pairs.share(track, pairs.weights())
    least, part = REACHED[track]
    assert count >= least
    assert share >= part
