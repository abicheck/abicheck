# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""A changed base list is graded by where it left every subobject.

Bug class: any edit to a base list was a break, although the object an existing
client sees can be byte-for-byte the same. The rule under test keeps the break
unless both sides record everything the claim needs. The random check places
fields with its own arithmetic and compares the two member maps.
"""

from __future__ import annotations

import json
import random

import pytest

from abicheck.compare.base_change_layout import grade_base_changes
from abicheck.model import AbiSnapshot, Fact, RecordType, TypeField
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.change_catalog.registry import Verdict
from abicheck.model.elf_facts import ElfMetadata, ElfSymbol
from abicheck.model.entities import DirectBase
from abicheck.model.source_name_table import AGGREGATE, TEMPLATE_SPECIALIZATION


def _record(name, fields=(), bases=(), size=64, access="public", **kw) -> RecordType:
    """*fields* are ``(name, bit offset)`` and *bases* ``(name, bit offset)``."""
    return RecordType(
        name=name,
        kind="struct",
        size_bits=size,
        data_size_bits=size,
        fields=[TypeField(name=n, type="int", offset_bits=o) for n, o in fields],
        bases=[b for b, _ in bases],
        virtual_bases=list(kw.pop("virtual", ())),
        base_offsets=dict(bases),
        base_access_fact=Fact.present({b: access for b, _ in bases}),
        cxx_direct_bases_fact=Fact.present(
            tuple(DirectBase(b, False, access) for b, _ in bases)
        ),
        vtable=list(kw.pop("vtable", ())),
        vptr_offset_bits_fact=Fact.present(kw.pop("vptr", None)),
        **kw,
    )


def _grade(old: list[RecordType], new: list[RecordType], **sides) -> str | None:
    snaps = [
        AbiSnapshot(library="l", version=str(i), types=types, **sides)
        for i, types in enumerate((old, new))
    ]
    for snap in snaps:
        if snap.elf is None:
            snap.elf = ElfMetadata(symbols=[ElfSymbol(name="use")])
    change = Change(kind=ChangeKind.TYPE_BASE_CHANGED, symbol="A", description="d")
    (graded,) = grade_base_changes([change], *snaps)
    return graded.effective_verdict.value if graded.effective_verdict else None


X = [("x", 0), ("y", 32)]
TAG = _record("Tag", size=8)
HALF = _record("Half", [("x", 0)], size=32)


@pytest.mark.parametrize(
    ("before", "after", "others", "verdict"),
    [
        (_record("A", X), _record("A", X, [("Tag", 0)]), [TAG], "COMPATIBLE_WITH_RISK"),
        (_record("A", X, [("Tag", 0)]), _record("A", X), [TAG], "API_BREAK"),
        # A base no client could convert to.
        (
            _record("A", X, [("Tag", 0)], access="private"),
            _record("A", X),
            [TAG],
            "COMPATIBLE",
        ),
        # A member hoisted into a base stays at its place.
        (
            _record("A", X),
            _record("A", [("y", 32)], [("Half", 0)]),
            [HALF],
            "COMPATIBLE_WITH_RISK",
        ),
        # Hoisted into a private one: ``a.x`` does not compile.
        (
            _record("A", X),
            _record("A", [("y", 32)], [("Half", 0)], access="private"),
            [HALF],
            "API_BREAK",
        ),
        # The same edit with one thing moved, resized, lost or unknown.
        (
            _record("A", X),
            _record("A", [("x", 32), ("y", 64)], [("Tag", 0)]),
            [TAG],
            None,
        ),
        (_record("A", X), _record("A", X, [("Tag", 0)], size=96), [TAG], None),
        (_record("A", X), _record("A", X[:1], [("Tag", 0)]), [TAG], None),
        (_record("A", X), _record("A", X[1:], [("Tag", 0)]), [TAG], None),
        (_record("A", X), _record("A", X, virtual=("Tag",)), [TAG], None),
        (_record("A", X), _record("A", X, [("Tag", 0)], vptr=0), [TAG], None),
        (
            _record("A", X),
            _record("A", [("x", None), ("y", 32)], [("Tag", 0)]),
            [TAG],
            None,
        ),
        # catch and dynamic_cast look a lost base up by name.
        (
            _record("A", X, [("Tag", 0)], vptr=0, vtable=["f"]),
            _record("A", X, vptr=0, vtable=["f"]),
            [TAG],
            None,
        ),
    ],
)
def test_the_layout_decides(before, after, others, verdict) -> None:
    assert _grade([before, *others], [after, *others]) == verdict


def test_an_unrecorded_base_offset_keeps_the_break() -> None:
    after = _record("A", X, [("Tag", 0)])
    after.base_offsets = {}
    assert _grade([_record("A", X), TAG], [after, TAG]) is None


@pytest.mark.parametrize("seed", range(60))
def test_agrees_with_a_member_map_on_random_splits(seed: int) -> None:
    """Cut a run of ints into bases at random on both sides: the finding is
    softened exactly when each name kept its place."""
    rng = random.Random(seed)
    names = ["a", "b", "c", "d"]

    def cut(order: list[str]) -> tuple[list[RecordType], dict[str, int]]:
        at = rng.randint(0, 3)
        placed = {name: 32 * i for i, name in enumerate(order)}
        base = _record("B", [(n, placed[n]) for n in order[:at]], size=32 * at or 8)
        own = [(n, placed[n]) for n in order[at:]]
        return [_record("A", own, [("B", 0)], size=128), base], placed

    order = names[:]
    if rng.random() < 0.5:
        rng.shuffle(order)
    old, before = cut(names)
    new, after = cut(order)
    assert (_grade(old, new) is not None) is (before == after)


@pytest.mark.parametrize(
    ("row", "after", "verdict"),
    [
        # ``A{1, 2}`` now initializes the base with 1.
        (["x", "y"], _record("A", X, [("Tag", 0)]), "API_BREAK"),
        # The members that moved to a base are no designators of ``A``.
        (["x", "y"], _record("A", X[1:], [("Half", 0)]), "API_BREAK"),
        # ``A{}`` says the same with and without a base.
        ([], _record("A", X, [("Tag", 0)]), "COMPATIBLE_WITH_RISK"),
        # Not an aggregate: nothing could be initialized member by member.
        (None, _record("A", X, [("Tag", 0)]), "COMPATIBLE_WITH_RISK"),
    ],
)
def test_an_aggregate_keeps_the_places_in_its_initializer(row, after, verdict) -> None:
    table = {} if row is None else {AGGREGATE + "A": json.dumps({"members": row})}
    old = [_record("A", X), TAG, HALF]
    assert _grade(old, [after, TAG, HALF], cxx_source_names=table) == verdict


TAG2 = _record("Tag2", size=8)
BOTH = [("Tag", 0), ("Tag2", 0)]


@pytest.mark.parametrize(
    ("aggregate", "before", "after", "verdict"),
    [
        (True, BOTH, BOTH[::-1], "API_BREAK"),
        (False, BOTH, BOTH[::-1], "COMPATIBLE"),
        (True, BOTH[:1], BOTH, "API_BREAK"),
        (True, BOTH, BOTH, "COMPATIBLE"),
    ],
)
def test_bases_come_first_in_the_initializer_and_in_order(
    aggregate, before, after, verdict
) -> None:
    row = {"members": [*(b for b, _ in before), "x", "y"]}
    table = {AGGREGATE + "A": json.dumps(row)} if aggregate else {}
    old, new = _record("A", X, before), _record("A", X, after)
    assert _grade([old, TAG, TAG2], [new, TAG, TAG2], cxx_source_names=table) == verdict


@pytest.mark.parametrize(
    ("written", "instances", "verdict"),
    [
        # The pattern has no layout: its instances answer for it.
        ([], ["A<int>"], "API_BREAK"),
        ([], ["A<int>", "A<long>"], "API_BREAK"),
        # A written specialization is another class, and none is left to ask.
        (["A< int >"], ["A<int>"], None),
        ([], [], None),
    ],
)
def test_a_template_is_graded_by_its_instances(written, instances, verdict) -> None:
    def side(bases):
        pattern = RecordType(
            name="A", kind="struct", bases=[b for b, _ in bases],
            is_template_pattern=True,
        )  # fmt: skip
        return [pattern, *(_record(name, X, bases) for name in instances), TAG]

    table = {AGGREGATE + "A": json.dumps({"members": ["x", "y"]})}
    table |= {TEMPLATE_SPECIALIZATION + name: "" for name in written}
    old, new = side([]), side([("Tag", 0)])
    assert _grade(old, new, cxx_source_names=table) == verdict


def test_one_moved_instance_breaks_the_whole_template() -> None:
    pattern = RecordType(name="A", kind="struct", is_template_pattern=True)
    moved = _record("A<Tag>", [("x", 32), ("y", 64)], [("Tag", 0)])
    old = [pattern, _record("A<int>", X), _record("A<Tag>", X), TAG]
    new = [pattern, _record("A<int>", X, [("Tag", 0)]), moved, TAG]
    assert _grade(old, new) is None


def test_a_base_is_named_from_the_scope_of_its_class() -> None:
    """``n::Tag`` is an empty class, not bytes with an unknown owner."""
    after = _record("Tag", size=8)
    after.qualified_name = "n::Tag"
    sides = []
    for bases in ([], [("Tag", 0)]):
        record = _record("A", X, bases)
        record.qualified_name = "n::A"
        record.cxx_direct_bases_fact = Fact.not_collected()
        elf = ElfMetadata(symbols=[ElfSymbol(name="use")])
        sides.append(
            AbiSnapshot(library="l", version="1", types=[record, after], elf=elf)
        )
    change = Change(kind=ChangeKind.TYPE_BASE_CHANGED, symbol="A", description="d")
    (graded,) = grade_base_changes([change], *sides)
    assert graded.effective_verdict is Verdict.COMPATIBLE_WITH_RISK


def test_an_empty_class_has_no_data_whatever_size_the_reader_states() -> None:
    old = _record("A", bases=[("Tag", 0)], size=8, access="private")
    new = _record("A", size=8)
    old.data_size_bits = 0
    assert _grade([old, TAG], [new, TAG]) == "COMPATIBLE"


def test_an_unrecorded_aggregate_is_named_in_the_reason() -> None:
    """Debug info alone cannot say whether braces initialized the class."""
    sides = [
        AbiSnapshot(library="l", version="1", types=types)
        for types in ([_record("A", X), TAG], [_record("A", X, [("Tag", 0)]), TAG])
    ]
    for side in sides:
        side.elf = ElfMetadata(symbols=[ElfSymbol(name="use")])
    change = Change(kind=ChangeKind.TYPE_BASE_CHANGED, symbol="A", description="d")
    (graded,) = grade_base_changes([change], *sides)
    assert "brace initialization" in graded.modulation_reason
