# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""Steps of a comparison that searched a whole snapshot once per finding.

Results are held to a plain restatement of each rule over random small inputs;
the cost to the number of times a snapshot's records are read.
"""

from __future__ import annotations

import random

import pytest

from abicheck.buildsource.source_graph import GraphEdge
from abicheck.buildsource.source_graph_compare import diff_edge_relations
from abicheck.checker_types import Change
from abicheck.compare import opaque_struct_downgrade as downgrade
from abicheck.compare.implicit_member_surface import drop_orphan_implicit_members
from abicheck.model import AbiSnapshot, Function, RecordType, Visibility
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.identity import EntityId, Namespace, entity_id_for_type


def _snapshot(records: list[RecordType]) -> AbiSnapshot:
    return AbiSnapshot(library="lib.so", version="1", types=records)


def _id(scope: str) -> EntityId:
    return entity_id_for_type((Namespace(scope),), "S")


def _records(rng: random.Random) -> list[RecordType]:
    return [
        RecordType(
            name=rng.choice(["S", "T", "a::S"]),
            kind="struct",
            qualified_name=rng.choice([None, "S", "a::S", "b::S", "b::T"]),
            entity_id=rng.choice([None, _id("a"), _id("b")]),
        )
        for _ in range(rng.randrange(4))
    ]


@pytest.mark.parametrize("seed", range(150))
def test_a_change_borrows_only_an_unambiguous_identity(seed: int) -> None:
    rng = random.Random(seed)
    old, new = _records(rng), _records(rng)
    name = rng.choice(["S", "T", "a::S", "b::S", "c::T"])
    every = old + new
    named = [r for r in every if name in (r.name, r.qualified_name)]
    leaf = name.rsplit("::", 1)[-1]
    ids = {
        r.entity_id
        for r in named or [r for r in every if leaf != name and r.name == leaf]
        if r.entity_id is not None
    }
    change = Change(ChangeKind.STRUCT_SIZE_CHANGED, name, "size")

    resolved = downgrade.resolve_struct_change_entity_id(
        change, _snapshot(old), _snapshot(new)
    )

    assert resolved.entity_id == (ids.pop() if len(ids) == 1 else None)


def test_records_are_indexed_once_for_all_changes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built = []

    class Counting(downgrade._RecordIdentities):
        def __init__(self, *snapshots: AbiSnapshot) -> None:
            built.append(len(snapshots))
            super().__init__(*snapshots)

    monkeypatch.setattr(downgrade, "_RecordIdentities", Counting)
    snapshot = _snapshot([RecordType(name="S", kind="struct", is_opaque=True)])
    changes = [
        Change(ChangeKind.STRUCT_SIZE_CHANGED, f"r{i}", "size") for i in range(50)
    ]
    kept, filtered = downgrade.downgrade_opaque_struct_changes(
        [*changes, Change(ChangeKind.STRUCT_SIZE_CHANGED, "S", "size")],
        snapshot,
        snapshot,
    )
    assert (len(kept), [c.symbol for c in filtered]) == (50, ["S"])
    assert built == [2]


@pytest.mark.parametrize("seed", range(80))
def test_edge_roles_differ_as_their_sets_do(seed: int) -> None:
    rng = random.Random(seed)

    def side() -> list[GraphEdge]:
        return [
            GraphEdge(
                rng.choice("ab"),
                rng.choice("cd"),
                "DECL_HAS_TYPE",
                attrs={"role": rng.choice(["", "param", "return"])},
            )
            for _ in range(rng.randrange(9))
        ]

    old, new = side(), side()
    want: dict[bool, list[tuple]] = {False: [], True: []}
    for key in sorted({e.key() for e in old} & {e.key() for e in new}):
        before, after = ({e.role for e in s if e.key() == key} for s in (old, new))
        if before != after:
            row = (*key, tuple(sorted(before)), tuple(sorted(after)))
            want[("" in before) != ("" in after)].append(row)

    changed, unknown = diff_edge_relations(old, new)

    def rows(found: list) -> list[tuple]:
        return [tuple(getattr(r, f) for f in r.__dataclass_fields__) for r in found]

    assert (rows(changed), rows(unknown)) == (want[False], want[True])


@pytest.mark.parametrize(
    ("owner", "other_side", "kept"),
    [
        ("a::S", ["b::T"], False),  # the class exists on one side only
        ("a::S", ["a::S"], True),
        ("a::S", ["b::S"], False),  # described here, so not that homonym
        ("c::S", ["b::S"], True),  # not described here: maybe that homonym
        ("c::S", ["b::T"], False),
    ],
)
def test_an_implicit_member_follows_its_class(
    owner: str, other_side: list[str], kept: bool
) -> None:
    def side(names: list[str]) -> AbiSnapshot:
        return _snapshot(
            [
                RecordType(name=n.split("::")[-1], kind="struct", qualified_name=n)
                for n in names
            ]
        )

    key = f"~{owner}"
    member = Function(
        name=f"~{owner.split('::')[-1]}",
        mangled=key,
        return_type="void",
        visibility=Visibility.HIDDEN,
        is_compiler_generated=True,
    )
    old_map, _ = drop_orphan_implicit_members(
        {key: member}, {}, side(["a::S"]), side(other_side)
    )
    assert (key in old_map) is kept
