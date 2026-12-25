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
from abicheck.model.entities import DirectBase
from abicheck.model.source_name_table import AGGREGATE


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
            from abicheck.model.elf_facts import ElfMetadata, ElfSymbol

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


def test_an_unrecorded_aggregate_is_named_in_the_reason() -> None:
    """Debug info alone cannot say whether braces initialized the class."""
    sides = [
        AbiSnapshot(library="l", version="1", types=types)
        for types in ([_record("A", X), TAG], [_record("A", X, [("Tag", 0)]), TAG])
    ]
    from abicheck.model.elf_facts import ElfMetadata, ElfSymbol

    for side in sides:
        side.elf = ElfMetadata(symbols=[ElfSymbol(name="use")])
    change = Change(kind=ChangeKind.TYPE_BASE_CHANGED, symbol="A", description="d")
    (graded,) = grade_base_changes([change], *sides)
    assert "brace initialization" in graded.modulation_reason
