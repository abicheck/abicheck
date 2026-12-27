# SPDX-License-Identifier: Apache-2.0
"""Header-only comparison rules on hand-built snapshots, without a compiler."""

from __future__ import annotations

import json

import pytest

from abicheck.compare.constant_forms import join_constant_forms
from abicheck.compare.free_function_linkage import staticness_differs
from abicheck.compare.function_evaluation import evaluation_changes
from abicheck.compare.linkage_flip import join_function_linkage_flips
from abicheck.diff_helpers import make_change
from abicheck.model import AbiSnapshot, Fact, Function, Param, source_name_table as keys
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.entities import EnumMember, EnumType
from abicheck.model.header_only_definition import (
    is_header_only_function,
    qualified_source_name,
)
from abicheck.model.member_kind import MemberKind

CONTEXT = {"@producer": "clang", "@header": "api.h", "@format": "2"}


def _function(mangled, *, exported, type_="int", **fields):
    return Function(
        name=fields.pop("name", "f"),
        mangled=mangled,
        return_type="int",
        params=[Param(name="x", type=type_)],
        source_header="api.h",
        in_public_contract_fact=Fact.present(True),
        declared_in_headers_fact=Fact.present(True),
        binary_exported_fact=Fact.present(exported),
        member_kind_fact=Fact.present(fields.pop("kind", MemberKind.FREE)),
        **fields,
    )


@pytest.mark.parametrize(
    "mangled,expected",
    [
        ("_Z1fi", "f"),
        ("_ZL1fi", "f"),
        ("_ZN1n1fEi", "n::f"),
        ("_ZN1nL1fEi", "n::f"),
        ("_ZN3one3twoL1fEi", "one::two::f"),
    ],
)
def test_internal_linkage_does_not_change_the_source_name(mangled, expected):
    assert qualified_source_name(_function(mangled, exported=False)) == expected


@pytest.mark.parametrize(
    "fields,expected",
    [
        ({"is_inline": True}, True),
        ({"is_static": True}, True),
        ({}, False),
        ({"is_inline": True, "is_virtual": True}, False),
        # On a member, ``static`` is not a linkage.
        ({"is_static": True, "kind": MemberKind.STATIC}, False),
    ],
)
def test_a_header_only_function_is_emitted_by_every_client(fields, expected):
    assert is_header_only_function(_function("_Z1fi", exported=False, **fields)) is (
        expected
    )
    assert not is_header_only_function(
        _function("_Z1fi", exported=True, is_inline=True)
    )


def test_a_linkage_flip_joins_one_declaration_of_the_same_signature():
    static = _function("_ZL1fi", exported=False, is_static=True)
    inline = _function("_Z1fi", exported=False, is_inline=True)
    exported = _function("_Z1fi", exported=True)
    overload = _function("_Z1fl", exported=False, is_inline=True, type_="long")

    def joined(old, new):
        maps = ({d.mangled: d for d in side} for side in (old, new))
        before, after = join_function_linkage_flips(*maps)
        return bool(before.keys() & after.keys())

    assert joined([static], [inline])
    assert joined([inline], [static])
    assert joined([static], [exported])
    assert not joined([exported], [static])
    assert not joined([static], [overload])


def test_static_on_a_member_is_the_implicit_this():
    member = {"is_inline": True, "kind": MemberKind.INSTANCE}
    static = {"is_inline": True, "is_static": True, "kind": MemberKind.STATIC}
    free = {"is_inline": True}
    internal = {"is_inline": True, "is_static": True}

    def differs(old, new, *, exported=False):
        return staticness_differs(
            _function("_Z1fi", exported=exported, **old),
            _function("_Z1fi", exported=False, **new),
        )

    assert differs(member, static)
    assert differs(static, member)
    assert not differs(internal, free)
    assert not differs(free, internal)


def _table(**patterns):
    """``name=[(parameters, specifier), ...]`` as the header backends write it."""
    table = {keys.EVALUATION_MODELLED: "", keys.TEMPLATES_MODELLED: ""}
    for name, overloads in patterns.items():
        table[keys.TEMPLATE_FUNCTION + name] = json.dumps(
            [["int", [p + "=" for p in params], ""] for params, _ in overloads]
        )
        marked = [[params, "", spec] for params, spec in overloads if spec]
        if marked:
            table[keys.TEMPLATE_EVALUATION + name] = json.dumps(marked)
    return table


def _evaluation(old, new):
    sides = (
        AbiSnapshot(library="l", version=v, from_headers=True, cxx_source_names=t)
        for v, t in (("1", old), ("2", new))
    )
    return [(c.kind.value, c.symbol) for c in evaluation_changes(*sides)]


def test_each_overload_of_a_pattern_is_matched_by_its_parameters():
    old = _table(f=[(["int"], "constexpr"), (["long"], ""), (["char"], "consteval")])
    new = _table(f=[(["int"], ""), (["long"], "consteval"), (["char"], "constexpr")])
    assert sorted(_evaluation(old, new)) == [
        ("func_became_consteval", "f"),
        ("func_constexpr_removed", "f"),
    ]
    # An overload that is gone, or one a constraint alone tells apart.
    assert _evaluation(old, _table(f=[(["short"], "")])) == []
    twins = _table(f=[(["int"], "constexpr"), (["int"], "consteval")])
    assert _evaluation(twins, _table(f=[(["int"], "")])) == []


def test_an_unread_table_proves_no_lost_specifier():
    old = _table(f=[(["int"], "constexpr")])
    unread = {keys.TEMPLATES_MODELLED: "", **_table(f=[(["int"], "")])}
    del unread[keys.EVALUATION_MODELLED]
    assert _evaluation(old, unread) == []
    assert _evaluation(old, None) == []


def _constants(*, macros=None, enumerators=(), context=CONTEXT):
    enums = [
        EnumType(name=f"[enumerator {n}]", members=[EnumMember(name=n, value=v)])
        for n, v in enumerators
    ]
    return AbiSnapshot(
        library="l",
        version="1",
        from_headers=True,
        enums=enums,
        public_macro_constants=None if macros is None else {**context, **macros},
    )


def _forms(changes, old, new):
    return [(c.kind.value, c.symbol) for c in join_constant_forms(changes, old, new)]


def test_a_macro_and_an_enumerator_of_one_name_are_one_constant():
    removed = make_change(
        ChangeKind.TYPE_REMOVED, symbol="[enumerator LIM]", description="gone"
    )
    old = _constants(macros={}, enumerators=[("LIM", 5)])
    assert _forms([removed], old, _constants(macros={"LIM": "5"})) == [
        ("public_constant_form_changed", "LIM")
    ]
    assert _forms([removed], old, _constants(macros={"LIM": "6"})) == [
        ("enum_member_value_changed", "LIM")  # what an old caller holds
    ]
    kept = [("type_removed", "[enumerator LIM]")]
    # Gone, unevaluated, or read by a pass that cannot be compared.
    assert _forms([removed], old, _constants(macros={})) == kept
    assert _forms([removed], old, _constants(macros={"LIM": "?"})) == kept
    assert _forms([removed], old, _constants()) == kept
    other = {**CONTEXT, "@producer": "other"}
    incomparable = _constants(macros={"LIM": "5"}, context=other)
    assert _forms([removed], old, incomparable) == kept
    # The macro's value comes from the environment, which differs.
    before = {**CONTEXT, "@env:OS": "a", "@deps:LIM": "OS"}
    after = {**CONTEXT, "@env:OS": "b", "@deps:LIM": "OS"}
    old = _constants(macros={}, enumerators=[("LIM", 5)], context=before)
    assert _forms([removed], old, _constants(macros={"LIM": "5"}, context=after)) == (
        kept
    )
    # A header set that gained a header still describes the same interface.
    wider = {**CONTEXT, "@header": "api.h/more.h"}
    old = _constants(macros={}, enumerators=[("LIM", -5)])
    assert _forms([removed], old, _constants(macros={"LIM": "-5"}, context=wider)) == [
        ("public_constant_form_changed", "LIM")
    ]
