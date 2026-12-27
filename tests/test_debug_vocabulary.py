# SPDX-License-Identifier: Apache-2.0
"""What an older DWARF version cannot write is not a change of the library."""

from __future__ import annotations

from dataclasses import replace
from itertools import combinations, product

import pytest

from abicheck.compare.debug_vocabulary import in_shared_vocabulary
from abicheck.compare.undefined_records import without_one_sided_definitions
from abicheck.extract.semantic_normalizer import normalize_header_ast
from abicheck.model import AbiSnapshot, EnumType, RecordType
from abicheck.model.atomic_spelling import canonical_atomics, without_atomics
from abicheck.model.debug_vocabulary import (
    DEBUG_VOCABULARY_KEY,
    DEFINITIONS,
    without_scopes,
)
from abicheck.model.identity import entity_id_for_type, entity_id_for_typedef
from abicheck.model.semantic_ir_legacy_adapter import (
    assert_snapshot_semantic_ir_consistent,
)
from abicheck.model.semantic_ir_record_layout import (
    entity_layout,
    with_restated_record_layout,
)
from abicheck.model.undefined_records import UNDEFINED_RECORDS_KEY


@pytest.mark.parametrize(
    ("written", "canonical", "plain"),
    [
        ("_Atomic(int)", "_Atomic int", "int"),
        ("_Atomic int", "_Atomic int", "int"),
        ("_Atomic(int *)", "_Atomic(int *)", "int *"),
        ("_Atomic(int) *", "_Atomic int *", "int *"),
        ("const _Atomic(unsigned long) *", "const _Atomic unsigned long *", None),
        ("my_Atomic *", "my_Atomic *", "my_Atomic *"),
        ("_Atomics", "_Atomics", None),
    ],
)
def test_atomic_spellings(written: str, canonical: str, plain: str | None) -> None:
    assert canonical_atomics(written) == canonical
    assert canonical_atomics(canonical) == canonical
    if plain is not None:
        assert without_atomics(written) == plain


@pytest.mark.parametrize(
    ("spelling", "plain"),
    [
        ("a::T *", "T *"),
        ("const a::b::T &", "const T &"),
        ("Box<a::T, 3>", "Box<T, 3>"),
        ("a::Box<int>", "Box<int>"),
        ("int", "int"),
        ("::T", "::T"),
    ],
)
def test_scopes_are_dropped_only_as_qualifiers(spelling: str, plain: str) -> None:
    assert without_scopes(spelling) == plain


def _side(types: str, enums: str, typedefs: str, **provenance: object) -> AbiSnapshot:
    snap = AbiSnapshot(
        library="l",
        version="1",
        types=[RecordType(name=n, kind="struct") for n in types],
        enums=[EnumType(name=n) for n in enums],
        typedefs=dict.fromkeys(typedefs, "int"),
    )
    snap.dump_provenance = provenance or None
    return snap


def _names(snap: AbiSnapshot) -> set[str]:
    store = snap.declarations
    return {*(t.name for t in store.types), *(e.name for e in store.enums)} | set(
        store.typedefs
    )


@pytest.mark.parametrize(("old_gap", "new_gap"), list(product((False, True), repeat=2)))
def test_only_a_side_with_the_gap_leaves_a_definition_undecided(
    old_gap: bool, new_gap: bool
) -> None:
    gap = {DEBUG_VOCABULARY_KEY: [DEFINITIONS]}
    old = _side("SA", "E", "t", **(gap if old_gap else {}))
    new = _side("SB", "F", "u", **(gap if new_gap else {}))
    old_view, new_view = without_one_sided_definitions(old, new)
    assert old_view is not None
    # What the old side alone defines is undecided when the new side has the gap.
    assert _names(old_view) == ({"S"} if new_gap else {"S", "A", "E", "t"})
    assert _names(new_view) == ({"S"} if old_gap else {"S", "B", "F", "u"})
    for view, lacks in ((old_view, old_gap), (new_view, new_gap)):
        stated = (view.dump_provenance or {}).get("extraction_limitations", [])
        assert bool(stated) == lacks
    # The inputs keep every record.
    assert _names(old) == {"S", "A", "E", "t"}


def test_a_declared_record_is_undecided_and_its_neighbours_are_not() -> None:
    old = _side("SAB", "", "")
    new = _side("S", "", "", **{UNDEFINED_RECORDS_KEY: ["A"]})
    old_view, _ = without_one_sided_definitions(old, new)
    assert old_view is not None
    assert _names(old_view) == {"S", "B"}  # B is really gone


def test_headers_decide_what_is_defined() -> None:
    old = _side("SA", "", "")
    new = _side("S", "", "", **{DEBUG_VOCABULARY_KEY: [DEFINITIONS]})
    new.from_headers = True
    assert without_one_sided_definitions(old, new) == (old, new)


@pytest.mark.parametrize("shared", ["", "t", "tu"])
@pytest.mark.parametrize("lacking", ["old", "new"])
def test_a_left_out_alias_leaves_every_table_of_the_side(
    shared: str, lacking: str
) -> None:
    """The alias stayed in the identity table alone, and the comparison refused
    the snapshot as contradicting itself."""

    def side(typedefs: str, **provenance: object) -> AbiSnapshot:
        snap = _side("S", "", typedefs, **provenance)
        store = snap.declarations
        store.typedef_entity_ids = {
            name: entity_id_for_typedef((), name) for name in typedefs
        }
        snap.semantic_ir = normalize_header_ast(
            types=[],
            enums=[],
            typedefs_qualified=store.typedefs,
            typedef_entity_ids=store.typedef_entity_ids,
            producer="dwarf",
        )
        return snap

    full = side(shared + "xyz")
    less = side(shared, **{DEBUG_VOCABULARY_KEY: [DEFINITIONS]})
    pair = (less, full) if lacking == "old" else (full, less)
    for view in without_one_sided_definitions(*pair):
        assert view is not None
        assert set(view.declarations.typedefs) == set(shared)
        assert set(view.declarations.typedef_entity_ids) == set(shared)
        assert_snapshot_semantic_ir_consistent(view)
    assert set(full.declarations.typedef_entity_ids) == set(shared + "xyz")


def _with_typedefs(names: str, **provenance: object) -> AbiSnapshot:
    targets = dict.fromkeys(names, "int")
    ids = {name: entity_id_for_typedef((), name) for name in names}
    snap = AbiSnapshot(
        library="l",
        version="1",
        typedefs=targets,
        typedef_entity_ids=ids,
        semantic_ir=normalize_header_ast(
            types=(),
            enums=(),
            typedefs_qualified=targets,
            typedef_entity_ids=ids,
            producer="dwarf",
        ),
    )
    snap.dump_provenance = provenance or None
    return snap


@pytest.mark.parametrize(
    "gone", [set(c) for n in range(1, 4) for c in combinations("ABC", n)]
)
def test_a_side_without_some_typedefs_can_still_be_rebuilt(gone: set[str]) -> None:
    """A typedef leaves with its identity, so a later step may copy the side."""
    full = _with_typedefs("ABC")
    silent = _with_typedefs(
        "".join(sorted(set("ABC") - gone)), **{UNDEFINED_RECORDS_KEY: sorted(gone)}
    )
    view, _ = without_one_sided_definitions(full, silent)
    rebuilt = replace(view)
    kept = set("ABC") - gone
    assert set(rebuilt.declarations.typedefs) == kept
    assert set(rebuilt.declarations.typedef_entity_ids) == kept
    assert {o.entity_id.leaf_name for o in rebuilt.semantic_ir.occurrences} == kept


@pytest.mark.parametrize("before", [(64, 32), (64, None), (None, None)])
@pytest.mark.parametrize("after", [(192, 64), (64, 64), (192, 32), (8, 8)])
def test_a_restated_record_carries_its_whole_layout(before, after) -> None:
    """The size of one definition may not stand beside the alignment of another."""

    def record(layout: tuple[int | None, int | None]) -> RecordType:
        size, align = layout
        return RecordType(
            name="S",
            kind="struct",
            size_bits=size,
            alignment_bits=align,
            entity_id=entity_id_for_type((), "S"),
        )

    old, new = record(before), record(after)
    snap = AbiSnapshot(
        library="l",
        version="1",
        types=[old],
        semantic_ir=normalize_header_ast(
            types=[old],
            enums=(),
            typedefs_qualified={},
            typedef_entity_ids={},
            producer="dwarf",
        ),
    )
    restated = with_restated_record_layout(snap.semantic_ir, [old], [new])
    (entity,) = restated.occurrences.values()
    assert tuple(fact.value for fact in entity_layout(entity)) == after


@pytest.mark.parametrize(
    ("gap", "said", "resolved", "common"),
    [
        ("atomic", "_Atomic int *", "int*", None),
        ("rvalue-reference", "int &&", "int&&", "int&"),
        ("rvalue-reference", "R (*)(R &&)", "{(R&&)->R}*", "{(R&)->R}*"),
        ("namespace", "a::R *", "a::R*", "R*"),
    ],
)
def test_a_resolved_slot_is_told_in_the_words_both_sides_have(
    gap: str, said: str, resolved: str, common: str | None
) -> None:
    """The slot's type and its spelling lose the same words, on both sides."""
    full = _side("", "", "", debug_info="dwarf")
    poor = _side("", "", "", debug_vocabulary_gaps=[gap])
    for snap in (full, poor):
        snap.declarations.typedefs["slot"] = said
        snap.resolved_slot_types = {"typedef\tslot": resolved}
    for pair in ((full, poor), (poor, full)):
        told = [side.resolved_slot_types for side in in_shared_vocabulary(*pair)]
        assert told == [{"typedef\tslot": common or resolved}] * 2
    assert full.resolved_slot_types == {"typedef\tslot": resolved}


def test_slots_that_only_a_scope_told_apart_are_left_out() -> None:
    full = _side("", "", "", debug_info="dwarf")
    full.resolved_slot_types = {
        "field\ta::R\tx": "int",
        "field\tb::R\tx": "long",
        "field\ta::S\tx": "a::R",
    }
    poor = _side("", "", "", debug_vocabulary_gaps=["namespace"])
    told, _ = in_shared_vocabulary(full, poor)
    assert told is not None
    assert told.resolved_slot_types == {"field\tS\tx": "R"}
