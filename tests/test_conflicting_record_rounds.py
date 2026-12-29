# SPDX-License-Identifier: Apache-2.0
"""The rounds of a name with several definitions, without a compiler."""

from __future__ import annotations

import itertools
from collections import Counter
from dataclasses import replace

import pytest
from hypothesis import given, strategies as st

from abicheck.compare.conflicting_debug_records import (
    merged_results,
    settle_conflicting_records,
)
from abicheck.detector_registry import registry
from abicheck.detectors import DetectorResult
from abicheck.extract.semantic_normalizer import normalize_header_ast
from abicheck.model import AbiSnapshot, RecordType, TypeField
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.decline_category import DeclineCategory
from abicheck.model.dwarf_facts import DwarfMetadata, FieldInfo, StructLayout
from abicheck.model.fact import Fact
from abicheck.model.identity import entity_id_for_type
from abicheck.model.semantic_ir_record_layout import (
    with_compiled_record_sizes,
    with_restated_record_layout,
)

SIZES = {"int": 4, "float": 4, "long": 8, "long long": 8}


def _layout(*members: tuple[str, str], union: bool = False) -> StructLayout:
    fields, offset, end = [], 0, 0
    for name, spelling in members:
        size = SIZES[spelling]
        at = 0 if union else -(-offset // size) * size
        fields.append(FieldInfo(name, spelling, at, size))
        offset, end = at + size, max(end, at + size)
    align = max(SIZES[t] for _, t in members)
    return StructLayout(
        name="S", byte_size=-(-end // align) * align, alignment=align,
        fields=fields, is_union=union,
    )  # fmt: skip


def _snapshot(version: str, first: StructLayout, *rest: StructLayout) -> AbiSnapshot:
    record = RecordType(
        name="S",
        kind="union" if first.is_union else "struct",
        is_union=first.is_union,
        size_bits=first.byte_size * 8,
        alignment_bits=first.alignment * 8,
        fields=[
            TypeField(name=f.name, type=f.type_name, offset_bits=f.byte_offset * 8)
            for f in first.fields
        ],
    )
    return AbiSnapshot(
        library="lib.so",
        version=version,
        types=[record],
        dwarf=DwarfMetadata(
            structs={"S": first}, struct_odr_conflicts={"S": list(rest)}, has_dwarf=True
        ),
    )


WIDE = [("x", "long"), ("b", "int"), ("c", "int"), ("d", "int")]
FIRST = (_layout(*WIDE), _layout(("x", "long long"), *WIDE[1:]))
SECOND = {
    "kind": (
        _layout(("x", "int")),
        _layout(("x", "int"), union=True),
        ChangeKind.TYPE_KIND_CHANGED,
    ),
    "retype": (
        _layout(("x", "int")),
        _layout(("x", "float")),
        ChangeKind.STRUCT_FIELD_TYPE_CHANGED,
    ),
}


@pytest.mark.parametrize("flips", list(itertools.product((False, True), repeat=2)))
@pytest.mark.parametrize("edit", SECOND)
def test_every_round_has_every_detector_and_its_own_records(edit, flips):
    before, after, kind = SECOND[edit]
    sides = []
    for version, pair, flip in zip(
        "12", zip(FIRST, (before, after), strict=True), flips, strict=True
    ):
        sides.append(_snapshot(version, *(reversed(pair) if flip else pair)))
    assert len(settle_conflicting_records(*sides)) == 2
    registry.ensure_loaded()
    changes, results = registry.run_all(*sides)
    alone, _ = registry.run_all(_snapshot("1", before), _snapshot("2", after))
    assert kind in {c.kind for c in alone}
    assert {(c.kind, c.symbol, c.old_value, c.new_value) for c in alone} <= {
        (c.kind, c.symbol, c.old_value, c.new_value) for c in changes
    }
    assert [r.name for r in results] == registry.detector_names


@pytest.mark.parametrize("flips", list(itertools.product((False, True), repeat=2)))
def test_the_order_of_the_definitions_does_not_decide_the_alignment(flips):
    """The record and its semantic IR both take the chosen definition's layout."""
    same, wide = _layout(*WIDE), _layout(("x", "int"), ("q", "long"))
    pairs = ((same, _layout(("x", "int"))), (same, wide))
    sides = [
        _snapshot(v, *(reversed(pair) if flip else pair))
        for v, pair, flip in zip("12", pairs, flips, strict=True)
    ]
    registry.ensure_loaded()
    changes, _ = registry.run_all(*sides)
    rows = {(c.kind, c.old_value, c.new_value) for c in changes if c.symbol == "S"}
    assert (ChangeKind.TYPE_ALIGNMENT_CHANGED, "32", "64") in rows
    assert ChangeKind.STRUCT_PACKING_CHANGED not in {kind for kind, *_ in rows}


def _change(symbol: str) -> Change:
    return Change(kind=ChangeKind.FUNC_REMOVED, symbol=symbol, description="gone")


def test_a_detector_counts_its_new_findings_of_every_round():
    results = [
        DetectorResult(
            "a",
            1,
            declined=(("S", "unknown"),),
            declined_categories=frozenset({DeclineCategory.COVARIANT_RECEIVER}),
        ),
        DetectorResult("b", 0, enabled=False, coverage_gap="no input"),
        DetectorResult("c", 0),
    ]
    answers = [
        DetectorResult(
            "a",
            2,
            declined=(("S", "unknown"), ("T", "unknown")),
            declined_categories=frozenset({DeclineCategory.COVARIANT_RESULT}),
        ),
        DetectorResult("b", 1),
        DetectorResult("c", 0),
    ]
    found = [_change("known"), _change("new"), _change("late")]
    merged = merged_results(results, answers, [_change("known")], found)
    assert [(r.name, r.changes_count, r.enabled) for r in merged] == [
        ("a", 2, True), ("b", 1, True), ("c", 0, True),
    ]  # fmt: skip
    assert merged[0].declined == (("S", "unknown"), ("T", "unknown"))
    assert merged[0].declined_categories == {
        DeclineCategory.COVARIANT_RECEIVER,
        DeclineCategory.COVARIANT_RESULT,
    }
    assert merged[1].coverage_gap is None


_ROW = st.tuples(st.sampled_from("ab"), st.sampled_from("stuv"))
_ROUND = st.lists(_ROW, unique=True)


class TestMergedResults:
    """Invariants of the merge, for any split of findings over the rounds."""

    @staticmethod
    def _merge(rounds: list[list[tuple[str, str]]]) -> dict[str, DetectorResult]:
        known: list[Change] = []
        results = [DetectorResult(name, 0) for name in "ab"]
        for rows in rounds:
            # Each detector names its own symbols, as each reports its own kinds.
            by_name = {n: [_change(n + s) for m, s in rows if m == n] for n in "ab"}
            answers = [
                DetectorResult(n, len(own), declined=tuple((c.symbol, n) for c in own))
                for n, own in by_name.items()
            ]
            found = [change for own in by_name.values() for change in own]
            results = merged_results(results, answers, known, found)
            known += found
        return {r.name: r for r in results}

    @given(st.lists(_ROUND, max_size=4))
    def test_a_count_is_the_number_of_distinct_findings(self, rounds):
        merged = self._merge(rounds)
        distinct = {row for rows in rounds for row in rows}
        counts = Counter(name for name, _ in distinct)
        assert {n: r.changes_count for n, r in merged.items()} == {
            n: counts[n] for n in "ab"
        }
        for name, result in merged.items():
            assert len(result.declined) == len(set(result.declined))
            assert set(result.declined) == {
                (n + s, n) for n, s in distinct if n == name
            }

    @given(st.lists(_ROUND, min_size=1, max_size=3))
    def test_a_repeated_round_adds_nothing(self, rounds):
        assert self._merge(rounds) == self._merge([*rounds, rounds[-1]])


_BITS = st.sampled_from([None, 8, 32, 64])


@given(_BITS, _BITS, _BITS, _BITS)
def test_a_restated_record_restates_its_semantic_layout(size, align, size2, align2):
    def record(name: str) -> RecordType:
        return RecordType(
            name=name, kind="struct", size_bits=size, alignment_bits=align,
            entity_id=entity_id_for_type((), name),
        )  # fmt: skip

    before = [record("S"), record("Other")]
    after = [replace(before[0], size_bits=size2, alignment_bits=align2), before[1]]
    ir = normalize_header_ast(
        types=before, enums=[], typedefs_qualified={}, typedef_entity_ids={},
        producer="castxml",
    )  # fmt: skip

    def layout(value, index):
        assert value is not None
        found = [
            (e.size_bits, e.alignment_bits)
            for key, e in value.occurrences.items()
            if key.entity_id == before[index].entity_id
        ]
        assert len(found) == 1
        return found[0]

    def fact(bits):
        return Fact.not_collected() if bits is None else Fact.present(bits)

    both = with_restated_record_layout(ir, before, after)
    assert layout(both, 0) == (fact(size2), fact(align2))
    # A header record takes only the compiled size.
    sizes = with_compiled_record_sizes(ir, before, after)
    assert layout(sizes, 0) == (fact(size2), fact(align))
    for value in (both, sizes):
        assert layout(value, 1) == (fact(size), fact(align))
    assert with_restated_record_layout(None, before, after) is None


def test_a_layout_the_record_did_not_state_is_kept():
    """The IR is the authority for a fact that disagrees with the old record."""
    held = RecordType(
        name="S", kind="struct", size_bits=32, alignment_bits=32,
        entity_id=entity_id_for_type((), "S"),
    )  # fmt: skip
    ir = normalize_header_ast(
        types=[held], enums=[], typedefs_qualified={}, typedef_entity_ids={},
        producer="castxml",
    )  # fmt: skip
    before = replace(held, alignment_bits=8)
    after = replace(held, alignment_bits=64)
    assert with_restated_record_layout(ir, [before], [after]) == ir
