# SPDX-License-Identifier: Apache-2.0
"""A baseline from before generation 151 lists more of an endless chain.

That is no removal. Everything else that left with it still is one."""

from __future__ import annotations

import pytest

from abicheck.checker import compare
from abicheck.model import AbiSnapshot, Function, RecordType, Visibility
from abicheck.model.change import Change, RemovedInstantiation
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.fact import Fact
from abicheck.model.special_member_identity import scope_of_demangled
from abicheck.policy.generation_drift_demotion import GENERATION_DRIFT_RULE
from abicheck.policy.specialization_chain_drift import (
    CHAIN_END_GENERATION,
    demote_specialization_chain_drift,
)
from abicheck.serialization import snapshot_from_dict, snapshot_to_dict
from abicheck.storage.generation_migrations import FACT_GENERATIONS_KEY


def _nested(template: str, depth: int) -> str:
    return "n::" + f"{template}<" * depth + "int" + ">" * depth


def _member(owner: str, *, exported: bool) -> Function:
    return Function(
        name="~" + owner,
        mangled=f"~{owner}",
        return_type="void",
        visibility=Visibility.PUBLIC if exported else Visibility.HIDDEN,
        binary_exported_fact=Fact.present(exported),
    )


def _snapshot(
    generation: int,
    types: list[str],
    exported: tuple[str, ...] = (),
    *,
    from_headers: bool = True,
) -> AbiSnapshot:
    document = snapshot_to_dict(
        AbiSnapshot(
            library="libx.so.1",
            version="1",
            from_headers=from_headers,
            ast_producer="castxml" if from_headers else None,
            types=[RecordType(name=t, kind="struct", size_bits=64) for t in types],
            functions=[_member(t, exported=t in exported) for t in types],
        )
    )
    document[FACT_GENERATIONS_KEY] = {
        "extractor": generation,
        "resolver": 2,
        "source": 0,
    }
    return snapshot_from_dict(document)


_CHAIN = [_nested("future", depth) for depth in range(1, 7)]
_BEFORE = CHAIN_END_GENERATION - 1


def _by_subject(old: AbiSnapshot, new: AbiSnapshot) -> dict[str, set[bool]]:
    """``{removed owner: whether its findings are drift}``."""
    found: dict[str, set[bool]] = {}
    for change in compare(old, new).changes:
        owner = change.symbol.removeprefix("~")
        found.setdefault(owner, set()).add(
            change.modulation_rule == GENERATION_DRIFT_RULE
        )
    return found


def test_the_end_of_the_chain_is_reported_and_does_not_gate() -> None:
    result = compare(
        _snapshot(_BEFORE, _CHAIN), _snapshot(CHAIN_END_GENERATION, _CHAIN[:2])
    )
    gone = [c for c in result.changes if "future" in c.symbol]
    assert gone and all(c.modulation_rule == GENERATION_DRIFT_RULE for c in gone)
    assert result.verdict.name not in {"BREAKING", "API_BREAK"}


def test_between_dumps_of_one_generation_it_is_a_removal() -> None:
    for generation in (_BEFORE, CHAIN_END_GENERATION):
        found = _by_subject(
            _snapshot(generation, _CHAIN), _snapshot(generation, _CHAIN[:2])
        )
        assert found and set().union(*found.values()) == {False}


@pytest.mark.parametrize(
    ("other", "why"),
    [
        ("n::Plain", "no template"),
        ("n::Box<int>", "not nested"),
        (_nested("vector", 2), "another template, with no chain"),
    ],
)
def test_what_else_left_is_still_removed(other: str, why: str) -> None:
    found = _by_subject(
        _snapshot(_BEFORE, [*_CHAIN, other]),
        _snapshot(CHAIN_END_GENERATION, _CHAIN[:2]),
    )
    assert found[other] == {False}, why


def test_an_exported_member_of_the_chain_is_still_removed() -> None:
    deep = _CHAIN[-1]
    old = _snapshot(_BEFORE, _CHAIN, exported=(deep,))
    result = compare(old, _snapshot(CHAIN_END_GENERATION, _CHAIN[:2]))
    (removed,) = [
        c for c in result.changes if c.symbol == f"~{deep}" and "func" in c.kind
    ]
    assert removed.modulation_rule is None
    assert result.verdict.name == "BREAKING"


def test_a_chain_both_sides_keep_excuses_nothing() -> None:
    """A header writes the deep type, so its shallower sibling really left."""
    found = _by_subject(
        _snapshot(_BEFORE, [_CHAIN[1], _CHAIN[2]]),
        _snapshot(CHAIN_END_GENERATION, [_CHAIN[2]]),
    )
    assert found[_CHAIN[1]] == {False}


def test_debug_information_followed_no_chain() -> None:
    found = _by_subject(
        _snapshot(_BEFORE, _CHAIN, from_headers=False),
        _snapshot(CHAIN_END_GENERATION, _CHAIN[:2], from_headers=False),
    )
    assert set().union(*found.values()) == {False}


def _drift(symbols: list[str], left: list[str], kept: list[str]) -> list[bool]:
    """Whether the removal of each of *symbols* reads as drift when the older
    side alone has the classes *left*."""
    declared = [
        Function(name=s, mangled=s, return_type="void", visibility=Visibility.HIDDEN)
        for s in symbols
    ]

    def side(types: list[str], functions: list[Function]) -> AbiSnapshot:
        return AbiSnapshot(
            library="libx.so.1",
            version="1",
            from_headers=True,
            types=[RecordType(name=t, kind="struct") for t in types],
            functions=functions,
        )

    changes = [Change(ChangeKind.INLINE_FUNCTION_REMOVED, s, "gone") for s in symbols]
    demote_specialization_chain_drift(
        changes, side([*kept, *left], declared), side(kept, []), _BEFORE, _BEFORE + 1
    )
    return [c.modulation_rule == GENERATION_DRIFT_RULE for c in changes]


def test_a_function_is_judged_by_its_class_not_by_the_types_it_mentions() -> None:
    names = {
        # n::v1::future<n::v1::future<n::v1::future<int>>>::get()
        "_ZN1n2v16futureINS1_INS1_IiEEEEE3getEv": True,
        # n::v1::future<n::v1::future<int>>::get()
        "_ZN1n2v16futureINS1_IiEEE3getEv": False,
        # n::v1::make(n::v1::future<n::v1::future<n::v1::future<int>>>)
        "_ZN1n2v14makeENS0_6futureINS1_INS1_IiEEEEE": False,
        "__abicheck_ctor__n::future<n::future<n::future<int>>>(int)": True,
        "__abicheck_ctor__n::Plain(n::future<n::future<n::future<int>>>)": False,
    }
    assert _drift(list(names), _CHAIN[2:], _CHAIN[:2]) == list(names.values())


@pytest.mark.parametrize(
    ("demangled", "scope"),
    [
        ("n::C<int>::f(int) const", "n::C<int>"),
        ("n::C<a, b>::operator unsigned long() const", "n::C<a,b>"),
        ("n::C<int>::operator=(n::C<int>&&)", "n::C<int>"),
        ("n::R<int> n::C<long int>::make<char>(char)", "n::C<long>"),
        ("f(int)", ""),
        ("", ""),
    ],
)
def test_the_scope_of_a_demangled_function(demangled: str, scope: str) -> None:
    assert scope_of_demangled(demangled) == scope


def test_an_aggregate_is_drift_only_if_all_it_lists_is() -> None:
    chain = ("_ZN1n6futureINS0_INS0_IiEEEEE3getEv", f"{_CHAIN[2]}::get()")
    plain = ("_ZN1n3BoxIiE3getEv", "n::Box<int>::get()")

    def drift(*members: tuple[str, str]) -> bool:
        change = Change(
            ChangeKind.INTERNAL_TEMPLATE_LEAKS_VIA_PUBLIC_API,
            "n::get",
            "changed",
            removed_instantiations=tuple(
                RemovedInstantiation(mangled=m, demangled=d) for m, d in members
            ),
        )
        functions = [
            Function(name=d, mangled=m, return_type="int", visibility=Visibility.HIDDEN)
            for m, d in members
        ]
        sides = [
            AbiSnapshot(
                library="l",
                version="1",
                from_headers=True,
                types=[RecordType(name=t, kind="struct") for t in types],
                functions=kept,
            )
            for types, kept in ((_CHAIN, functions), (_CHAIN[:2], []))
        ]
        demote_specialization_chain_drift([change], *sides, _BEFORE, _BEFORE + 1)
        return change.modulation_rule == GENERATION_DRIFT_RULE

    assert drift(chain)
    assert not drift(chain, plain)
    assert not drift()


def test_an_alias_is_judged_by_its_class() -> None:
    def drift(scope: str) -> bool:
        text = f"Typedef removed: value_type ({scope}::value_type)"
        change = Change(ChangeKind.TYPEDEF_REMOVED, "value_type", text)
        old, new = (_snapshot(_BEFORE, t) for t in (_CHAIN, _CHAIN[:2]))
        demote_specialization_chain_drift([change], old, new, _BEFORE, _BEFORE + 1)
        return change.modulation_rule == GENERATION_DRIFT_RULE

    assert drift(_CHAIN[2])
    assert not drift(_CHAIN[1])


def test_a_helper_instantiated_for_a_class_of_the_chain_left_with_it() -> None:
    base = "~n::base<n::future<n::future<int>>>"
    helper = "n::base<int>"
    assert _drift([base], _CHAIN[2:], [*_CHAIN[:2], helper]) == [True]
    # The template itself is gone: nobody can name any instantiation of it.
    assert _drift([base], [*_CHAIN[2:], helper], _CHAIN[:2]) == [False]
    # Its argument belongs to no class of the chain.
    other = "~n::base<n::vector<n::vector<int>>>"
    assert _drift([other], _CHAIN[2:], [*_CHAIN[:2], helper]) == [False]
