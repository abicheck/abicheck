"""The inventory of common library edits matches the edits, and its table is current.

The table (``abiforge/COMMON_EDITS.md``) is what a reader trusts, so each of its
claims is checked against another source: the edits against the steps, earlier
operators against the registry, theorems against the Lean files, and the outcome
of siblings against each other.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pytest

from abicheck.model import AbiSnapshot
from abiforge.model import common_patterns as inventory
from abiforge.model.common_debug_info import (
    CLANG_UNRECORDED,
    GCC_UNDECIDED,
    INLINE_COPY,
    MAY_BE_HARMLESS,
    MAY_BREAK,
    SYMBOLS_KEPT,
    UNRECORDED,
    excuse,
    headerless_rules,
    matching,
)
from abiforge.model.common_edits import Form, Seed, Step, check_siblings, covering
from abiforge.model.common_seeds import COMMON_SEEDS, STEPS
from abiforge.model.config import Flags, Toolchain, default_config
from abiforge.model.finding import ANY_ENTITY, EntityClaim, EntityRef, Finding
from abiforge.model.space import edit_classes_without_operator
from abiforge.operators import OP_BY_NAME
from abiforge.operators.common import COMMON_OPERATORS, CORPUS_OPERATORS
from abiforge.run import cells
from abiforge.run.cells import CellContext
from abiforge.run.common_debug_info import _targets
from abiforge.run.common_oracle import Observed, problem
from abiforge.run.harness import Built

pytestmark = pytest.mark.platform_independent_matrix

LEAN = Path(__file__).resolve().parents[1] / "formal" / "lean" / "AbiLean"
#: Reported errors per domain they were found in, counted by hand from the
#: reports: a case dropped from the inventory changes a count.
REPORTED = {
    "CT": 11,
    "CFD": 12,
    "cxx-classes": 10,
    "cxxv": 10,
    "cxx-templates": 13,
    "STD": 10,
    "cxxfn": 12,
    "CFG": 8,
    "PROP": 6,
}


def test_the_table_is_current() -> None:
    assert inventory.TABLE.read_text(encoding="utf-8") == inventory.render(), (
        "run python -m abiforge.model.common_patterns --write"
    )


def test_every_reported_case_is_in_exactly_one_pattern() -> None:
    ids = [c.id for p in inventory.PATTERNS for c in p.cases]
    assert len(ids) == len(set(ids))
    expected = {
        f"{d}-{n}" for d, count in REPORTED.items() for n in range(1, count + 1)
    }
    assert {re.sub(r"-0(\d)$", r"-\1", i) for i in ids} == expected


def test_every_step_family_belongs_to_one_pattern() -> None:
    claimed = Counter(f for p in inventory.PATTERNS for f in p.families)
    assert set(claimed.values()) == {1}
    assert set(claimed) == {step.pattern for _, step in STEPS.values()}


def test_a_pattern_names_real_operators_and_theorems() -> None:
    generated = {op.name for op in COMMON_OPERATORS}
    for pattern in inventory.PATTERNS:
        assert pattern.escaped in inventory.ESCAPES
        for name in pattern.existing:
            assert name in OP_BY_NAME, (pattern.title, name)
            assert name not in generated, (
                "an edit of this inventory was not there before"
            )
        for rule in pattern.lean:
            module, theorem = rule.split(".", 1)
            text = (LEAN / f"{module}.lean").read_text(encoding="utf-8")
            leaf = theorem.rsplit(".", 1)[-1]
            assert re.search(rf"^theorem {leaf}\b", text, re.M), rule


@pytest.mark.parametrize("seed", COMMON_SEEDS, ids=lambda s: s.name)
def test_every_edit_has_a_sibling_with_the_opposite_outcome(seed: Seed) -> None:
    assert check_siblings(seed.steps) == []


def test_the_sibling_check_rejects_a_pair_that_agrees() -> None:
    """The check itself fails on two harmless edits that name each other."""
    a = Step("a", "p", Form("int $;"), Form("int  $;"), "none", "x", sibling="b")
    b = Step("b", "p", Form("int $;"), Form("int   $;"), "none", "x", sibling="a")
    assert check_siblings((a, b))
    assert check_siblings((a,))


def test_the_corpus_subset_shows_every_axis_value() -> None:
    """Each value of each axis of each family is in the registry, and the rest is
    left to the lane product."""

    def marks(steps: tuple[Step, ...]) -> set[tuple[str, str, str]]:
        return {(s.pattern, axis, v) for s in steps for axis, v in s.point.items()} | {
            (s.pattern, "outcome", s.breaks) for s in steps
        }

    registered = {op.name for op in CORPUS_OPERATORS}
    for seed in COMMON_SEEDS:
        kept = covering(seed.steps)
        assert marks(kept) == marks(seed.steps)
        assert {s.name for s in seed.steps if not s.point} <= {s.name for s in kept}
        assert {s.name for s in kept} <= registered
    assert len(CORPUS_OPERATORS) < len(COMMON_OPERATORS)


def test_the_edits_cover_the_classes_added_with_them() -> None:
    assert edit_classes_without_operator() == ()


@pytest.mark.parametrize(
    ("table", "compatible"),
    [
        (UNRECORDED, False),
        (SYMBOLS_KEPT, False),
        (INLINE_COPY, False),
        (CLANG_UNRECORDED, False),
        (GCC_UNDECIDED, False),
        (MAY_BE_HARMLESS, False),
        (MAY_BREAK, True),
    ],
    ids=[
        "unrecorded",
        "symbols-kept",
        "inline-copy",
        "clang",
        "gcc",
        "may-be-harmless",
        "may-break",
    ],
)
def test_every_excuse_of_the_debug_info_lane_is_used(table, compatible) -> None:
    for glob in table:
        used = [
            name
            for name, (_, step) in STEPS.items()
            if matching({glob: "why"}, name) and step.compatible is compatible
        ]
        assert used, glob


@pytest.mark.parametrize("name", tuple(STEPS))
def test_an_excuse_reaches_no_lane_with_headers(name) -> None:
    config = default_config("c", Toolchain("gcc", 13, "gcc", "g++"))
    for rule in headerless_rules(STEPS[name][1]):
        assert not rule.when(config)
        clang = config.with_(producer=Toolchain("clang", 18, "clang", "clang++"))
        lanes = [
            c.with_(evidence="binary", flags=Flags(opt=opt))
            for c in (config, clang)
            for opt in ("O0", "O2")
        ]
        assert any(rule.when(lane) for lane in lanes)


@pytest.mark.parametrize(
    ("breaks", "silent", "probe", "seen", "accepted"),
    [
        # A break the old client shows needs no excuse, and gets none.
        ("source", False, "", Observed(True, True, False), True),
        ("source", True, "sizeof($)", Observed(True, True, False, probed=True), False),
        ("binary", True, "sizeof($)", Observed(False, True, True, probed=True), False),
        # A break it does not show needs a measurement that tells the forms apart.
        ("source", False, "", Observed(True, True, True), False),
        ("source", True, "", Observed(True, True, True), False),
        ("source", True, "sizeof($)", Observed(True, True, True), False),
        ("source", True, "sizeof($)", Observed(True, True, True, probed=True), True),
        ("binary", True, "sizeof($)", Observed(True, True, True, probed=True), True),
        # Less than what the client shows is never accepted.
        ("source", True, "sizeof($)", Observed(False, True, True, probed=True), False),
        ("none", False, "", Observed(True, False, True), False),
        ("none", False, "", Observed(True, True, True), True),
    ],
)
def test_an_unshown_break_needs_a_measurement(
    breaks, silent, probe, seen, accepted
) -> None:
    step = Step(
        "a",
        "p",
        Form("int $;"),
        Form("long $;"),
        breaks,
        "x",
        silent=silent,
        probe=probe,
    )
    assert (problem(step, seen) is None) is accepted


@pytest.mark.parametrize("impact", ["COMPATIBLE", "BREAKING"])
def test_a_kind_forbidden_everywhere_is_found_on_any_subject(impact) -> None:
    claim = EntityClaim(EntityRef(ANY_ENTITY), False, frozenset({"BAD"}))
    said = claim.violation(
        (Finding("GOOD", "f"), Finding("BAD", "g", impact=impact)), {}
    )
    assert said == f"false claim BAD on {ANY_ENTITY}"
    assert claim.violation((Finding("GOOD", "f", impact=impact),), {}) is None


def test_the_debug_info_lane_keeps_every_forbidden_kind() -> None:
    """Evidence that cannot show the edit excuses silence, never a false cause."""
    claim = EntityClaim(EntityRef(ANY_ENTITY), False, frozenset({"BAD"}))
    excused = [step for _, step in STEPS.values() if excuse(step)]
    assert {step.compatible for step in excused} == {True, False}
    for step in excused:
        for rule in headerless_rules(step, (claim,)):
            assert rule.changes["claims"] == (claim,)
    by_name = {op.name: op for op in COMMON_OPERATORS}
    for name, (_, step) in STEPS.items():
        stated = [c.kinds for c in by_name[name].claims if not c.required]
        assert stated == ([frozenset(step.forbids)] if step.forbids else [])


def test_a_stored_baseline_is_read_back_once(tmp_path, monkeypatch) -> None:
    built = Built(tmp_path, tmp_path / "l.so", tmp_path / "l.h", AbiSnapshot("l", "1"))
    context = CellContext.at(tmp_path / "cells", stored=True)
    stored = context.baseline(built)
    assert stored.snapshot is not built.snapshot
    assert stored.snapshot.library == "l"
    assert (tmp_path / "saved.json").is_file()
    assert context.baseline(built) is stored

    def refuse(*_: object) -> None:
        raise TypeError("cannot write")

    monkeypatch.setattr(cells, "round_trip_snapshot", refuse)
    other = Built(tmp_path, tmp_path / "m.so", tmp_path / "l.h", built.snapshot)
    with pytest.raises(TypeError, match="cannot write"):
        context.baseline(other)


def test_debug_info_references_are_told_apart_by_what_they_stand_for() -> None:
    """Two typedefs `T` differ by their target; a cycle ends."""

    def entry(offset: str, tag: str, name: str = "", type_: str = "") -> list[str]:
        lines = [f" <1><{offset}>: Abbrev Number: 3 ({tag})"]
        if name:
            lines.append(f"    <{offset}>   DW_AT_name        : {name}")
        if type_:
            lines.append(f"    <{offset}>   DW_AT_type        : <0x{type_}>")
        return lines

    seen = _targets(
        [
            *entry("10", "DW_TAG_base_type", "int"),
            *entry("20", "DW_TAG_base_type", "float"),
            *entry("30", "DW_TAG_typedef", "T", "10"),
            *entry("40", "DW_TAG_typedef", "T", "20"),
            *entry("50", "DW_TAG_pointer_type", type_="40"),
            *entry("60", "DW_TAG_pointer_type", type_="60"),
        ]
    )
    assert seen["30"] != seen["40"]
    assert seen["50"].endswith(seen["40"]) and seen["50"] != seen["40"]
    assert seen["60"] == "DW_TAG_pointer_type of ref"
