# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""Which exported symbols a changed type reaches.

Bug class: attribution followed fields and nothing else, so a type reached
through an alias, a base class, a member function's own class or an exported
variable was reported as used by nobody. The oracle for the random graphs is a
transitive closure over the generated edges, computed here.
"""

from __future__ import annotations

import random

import pytest

from abicheck.compare.type_impact import TypeImpact
from abicheck.model import (
    AbiSnapshot,
    Function,
    Param,
    RecordType,
    TypeField,
    Variable,
)
from abicheck.model.entities import EnumType
from abicheck.model.fact import Fact


def _fn(name: str, parameter: str, returns: str = "void") -> Function:
    return Function(
        name=name,
        mangled=name,
        return_type=returns,
        params=[Param(name="p", type=parameter)] if parameter else [],
    )


def _record(name: str, *fields: str, bases: tuple[str, ...] = (), **kw) -> RecordType:
    return RecordType(
        name=name,
        kind="struct",
        fields=[TypeField(name=f"f{i}", type=t) for i, t in enumerate(fields)],
        bases=list(bases),
        **kw,
    )


def _users(snap: AbiSnapshot, label: str) -> set[str]:
    impact = TypeImpact(snap, snap.function_map, [label])
    return {linker for _, linker in impact.symbols_for(label)}


LEAF = _record("Leaf", "int")
WAYS = {
    "parameter": ([], {}, [_fn("use", "Leaf *")], []),
    "return": ([], {}, [_fn("use", "", "const Leaf &")], []),
    "field": ([_record("H", "Leaf")], {}, [_fn("use", "H *")], []),
    "pointer_field": ([_record("H", "Leaf *")], {}, [_fn("use", "H *")], []),
    "base": ([_record("H", bases=("Leaf",))], {}, [_fn("use", "H *")], []),
    "virtual_base": (
        [_record("H", virtual_bases=["Leaf"])],
        {},
        [_fn("use", "H *")],
        [],
    ),
    "alias": ([], {"L": "Leaf"}, [_fn("use", "L *")], []),
    "alias_of_an_alias": ([], {"L": "Leaf", "M": "L"}, [_fn("use", "M")], []),
    "alias_in_a_field": (
        [_record("H", "L")],
        {"L": "Leaf"},
        [_fn("use", "H *")],
        [],
    ),
    "callback": ([], {"cb": "void (*)(Leaf *)"}, [_fn("use", "cb")], []),
    "variable": (
        [],
        {},
        [],
        [Variable(name="use", mangled="use", type="Leaf[4]")],
    ),
}


@pytest.mark.parametrize("way", WAYS)
def test_every_way_to_use_a_type_counts(way: str) -> None:
    records, typedefs, functions, variables = WAYS[way]
    other = [_record("Leaf2", "int"), _record("Other", "Leaf2")]
    snap = AbiSnapshot(
        library="l",
        version="1",
        types=[LEAF, *records, *other],
        typedefs=typedefs,
        functions=[*functions, _fn("unrelated", "Other *")],
        variables=variables,
    )
    assert _users(snap, "Leaf") == {"use"}
    assert _users(snap, "Leaf2") == {"unrelated"}


def test_a_member_function_uses_its_own_class() -> None:
    member = Function(name="C::get", mangled="_ZN1C3getEv", return_type="int")
    static = Function(
        name="C::make", mangled="_ZN1C4makeEv", return_type="int", is_static=True
    )
    snap = AbiSnapshot(
        library="l",
        version="1",
        types=[LEAF, _record("C", "Leaf")],
        functions=[member, static],
    )
    assert _users(snap, "Leaf") == {"_ZN1C3getEv"}


def test_an_enum_is_reached_like_a_record() -> None:
    snap = AbiSnapshot(
        library="l",
        version="1",
        types=[_record("H", "Color")],
        enums=[EnumType(name="Color")],
        functions=[_fn("use", "H *"), _fn("other", "int")],
    )
    assert _users(snap, "Color") == {"use"}


def test_same_leaf_in_two_scopes_is_two_types() -> None:
    snap = AbiSnapshot(
        library="l",
        version="1",
        types=[
            _record("C", qualified_name="a::C"),
            _record("C", qualified_name="b::C"),
        ],
        functions=[_fn("use_a", "a::C *"), _fn("use_b", "b::C *")],
    )
    assert _users(snap, "a::C") == {"use_a"}
    assert _users(snap, "b::C") == {"use_b"}


@pytest.mark.parametrize("seed", range(40))
def test_matches_a_transitive_closure_on_random_graphs(seed: int) -> None:
    rng = random.Random(seed)
    names = [f"t{i}" for i in range(rng.randint(2, 9))]
    # Pointers make cycles legal, and a cycle is where a memoized walk goes wrong.
    edges = {
        (user, part)
        for user in names
        for part in names
        if user != part and rng.random() < 0.2
    }
    as_base = {e for e in edges if e[0] > e[1] and rng.random() < 0.4}
    snap = AbiSnapshot(
        library="l",
        version="1",
        types=[
            _record(
                name,
                *(f"{p} *" for u, p in sorted(edges - as_base) if u == name),
                bases=tuple(p for u, p in sorted(as_base) if u == name),
            )
            for name in names
        ],
        functions=[_fn(f"use_{n}", f"{n} *") for n in names if rng.random() < 0.5],
    )
    reaches = {(a, b): a == b or (a, b) in edges for a in names for b in names}
    for k in names:
        for a in names:
            for b in names:
                reaches[a, b] = reaches[a, b] or (reaches[a, k] and reaches[k, b])
    impact = TypeImpact(snap, snap.function_map)
    for part in names:
        expected = {
            f.mangled
            for f in snap.declarations.functions
            if reaches[f.mangled.removeprefix("use_"), part]
        }
        assert {m for _, m in impact.symbols_for(part)} == expected, (part, edges)


@pytest.mark.parametrize(
    ("identity", "recorded", "reached"),
    [
        ("a::T", "b::T", False),
        ("a::T", "a::T", True),
        # An inline or unnamed scope one of the names leaves out.
        ("a::T", "a::v1::T", True),
        ("a::v1::T", "a::T", True),
        ("T", "b::T", True),
        (None, "b::T", True),
    ],
)
def test_an_identity_rules_out_a_homonym_of_another_scope(
    identity: str | None, recorded: str, reached: bool
) -> None:
    """``T`` in the slot is ``a::T``, of which nothing else is recorded."""
    use = _fn("use", "T *")
    if identity is not None:
        use.params[0].type_identities_fact = Fact.present((identity,))
    snap = AbiSnapshot(
        library="l",
        version="1",
        functions=[use],
        types=[_record("T", "int", qualified_name=recorded)],
    )
    assert _users(snap, recorded) == ({"use"} if reached else set())
