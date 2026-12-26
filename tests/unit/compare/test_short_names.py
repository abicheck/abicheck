# SPDX-License-Identifier: Apache-2.0
"""What a short name denotes, and what a class stops letting others use.

``tests/test_api_names_callers_integration.py`` holds the same rules to
compiled clients. Here the lookup of ``[namespace.qual]`` is checked by itself,
and each demotion stands next to the case that lacks a part of its proof.
"""

from __future__ import annotations

from typing import Any

import pytest

from abicheck.checker import compare
from abicheck.compare.short_names import RenamedTypes, ScopeLookup
from abicheck.model import (
    AbiSnapshot,
    EnumMember,
    EnumType,
    Function,
    TypeField,
    Visibility,
    source_name_table as keys,
)
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.fact import Fact
from tests.unit.compare.test_api_names import MARK, record
from tests.unit.compare.test_source_names import fn, found, member, snap

_INLINE, _DIRECTIVE = keys.INLINE_NAMESPACE, keys.USING_DIRECTIVE


def _overload(space: str, taken: str = "i") -> Function:
    nested = "".join(f"{len(part)}{part}" for part in space.split("::"))
    return fn(f"{space}::f", f"_ZN{nested}1fE{taken}")


@pytest.mark.parametrize(
    ("rows", "spaces", "denoted"),
    [
        # Its own names and those of its inline namespaces are one set.
        ({}, ["n"], {"n::f"}),
        ({f"{_INLINE}n::a": ""}, ["n", "n::a"], {"n::f", "n::a::f"}),
        ({f"{_INLINE}n::a": "", f"{_INLINE}n::a::b": ""}, ["n::a::b"], {"n::a::b::f"}),
        ({}, ["n::a"], set()),
        # A directive is read only where that set is empty.
        ({f"{_DIRECTIVE}n a": ""}, ["n::a"], {"n::a::f"}),
        ({f"{_DIRECTIVE}n a": ""}, ["n", "n::a"], {"n::f"}),
        ({f"{_DIRECTIVE}n m": ""}, ["m"], {"m::f"}),
        # Two namespaces that nominate each other end the walk.
        ({f"{_DIRECTIVE}n m": "", f"{_DIRECTIVE}m n": ""}, ["m"], {"m::f"}),
        # A using-declaration adds what it names to the set.
        ({f"{keys.USING}n::f": [member("m", "f")]}, ["m", "n"], {"n::f", "m::f"}),
    ],
)
def test_qualified_lookup(
    rows: dict[str, Any], spaces: list[str], denoted: set[str]
) -> None:
    side = snap({**MARK, **rows}, functions=[_overload(s) for s in spaces])
    assert {e.name for e in ScopeLookup(side).find("n", "f")} == denoted


def _shaped(
    spaces: tuple[str, ...], inline: str, *order: str, vtable: Any = ()
) -> AbiSnapshot:
    def shape(space: str) -> Any:
        names = order if space == inline else ("x", "y")
        fields = [
            TypeField(name=n, type="int", offset_bits=32 * i)
            for i, n in enumerate(names)
        ]
        return record(f"n::{space}::S", *fields, size_bits=64, vtable=list(vtable))

    rows = {**MARK, f"{_INLINE}n::{inline}": ""}
    return snap(rows, types=[shape(s) for s in spaces])


@pytest.mark.parametrize(
    ("order", "vtable", "alike"),
    [
        (("x", "y"), (), True),
        (("y", "x"), (), False),
        (("x",), (), False),
        # Such objects carry the type information of their own class.
        (("x", "y"), ("_ZN1n2v21S1fEv",), False),
    ],
)
def test_a_version_beside_the_old_one(
    order: tuple[str, ...], vtable: tuple[str, ...], alike: bool
) -> None:
    old = _shaped(("v1",), "v1", "x", "y", vtable=vtable)
    new = _shaped(("v1", "v2"), "v2", *order, vtable=vtable)
    assert RenamedTypes(old, new).alike("n::v1::S", "n::v2::S") is alike
    if not vtable:
        lost = ("using_declaration_removed", "n::S") in found(old, new)
        assert lost is not alike


def test_an_unmodelled_table_proves_no_two_types_alike() -> None:
    old, new = _shaped(("v1",), "v1", "x", "y"), _shaped(("v1", "v2"), "v2", "x", "y")
    old.cxx_source_names = {"x": ""}
    assert not RenamedTypes(old, new).alike("n::v1::S", "n::v2::S")


@pytest.mark.parametrize("offered", [True, False])
@pytest.mark.parametrize("scoped", [True, False])
def test_an_enumeration_that_moved(scoped: bool, offered: bool) -> None:
    def side(space: str, table: dict[str, Any], **extra: Any) -> AbiSnapshot:
        enum = EnumType(
            name="E",
            qualified_name=f"{space}::E",
            members=[EnumMember(name="A", value=1)],
            is_scoped=scoped,
        )
        return snap({**MARK, **table}, enums=[enum], **extra)

    names = {"E": "", **({"A": "b::E::A"} if offered else {})}
    using = {f"{keys.USING}a::E": [["type", "b", "E", "", "", "public"]]}
    old = side("a", {})
    new = side("b", using, enum_using_bindings={"a": names})
    kinds = {c.kind.value for c in compare(old, new).changes}
    # ``using b::E;`` leaves the enumerators of an unscoped one behind.
    assert ("type_removed" in kinds) is not (scoped or offered), kinds


@pytest.mark.parametrize(
    ("kept", "reported"),
    [("public", False), ("private", True), ("opaque", False), ("gone", False)],
)
def test_a_member_class_that_is_public_no_more(kept: str, reported: bool) -> None:
    row = {f"{keys.SPECIAL_MEMBERS}O": "{}"}
    nested = {f"{keys.SPECIAL_MEMBERS}O::I": "{}"}
    outer = record("O")
    inner = record("O::I", is_opaque=kept == "opaque")
    old = snap({**MARK, **row, **nested}, types=[outer, record("O::I")])
    new = snap(
        {**MARK, **row, **(nested if kept == "public" else {})},
        types=[outer, *([inner] if kept != "gone" else [])],
    )
    assert (("field_access_changed", "O") in found(old, new)) is reported


@pytest.mark.parametrize(
    ("lost", "verdict"),
    [
        ("format", "COMPATIBLE"),
        ("sentinel,warn_unused_result", "COMPATIBLE"),
        ("format_arg", "COMPATIBLE_WITH_RISK"),
        ("format,malloc", "COMPATIBLE_WITH_RISK"),
    ],
)
def test_a_lost_attribute_only_a_warning_answered_to(lost: str, verdict: str) -> None:
    mark = {keys.SCOPES_MODELLED: f"{lost},pure", "x": ""}
    functions = [fn("f", "f")]
    old = snap({**mark, f"{keys.ATTRIBUTES}f": lost}, functions=functions)
    result = compare(old, snap(mark, functions=functions))
    assert [c.kind.value for c in result.changes] == ["func_contract_attribute_removed"]
    assert result.verdict.value == verdict


@pytest.mark.parametrize(
    ("used_by_header", "verdict"),
    [(False, "API_BREAK"), (True, "COMPATIBLE_WITH_RISK")],
)
def test_a_withdrawn_friend_the_headers_only_declare(
    used_by_header: bool, verdict: str
) -> None:
    held = [TypeField(name="p", type="n::Probe *", offset_bits=0)]
    types = [
        record("n::C", *(held if used_by_header else ())),
        record("n::Probe", is_opaque=True),
    ]
    old = snap({**MARK, f"{keys.FRIEND_CLASS}n::C n::Probe": ""}, types=types)
    result = compare(old, snap(MARK, types=types))
    assert result.verdict.value == verdict, result.changes


@pytest.mark.parametrize(
    ("declared", "quiet"),
    [
        ({"is_inline": True}, True),
        # Deleted, it is found and rejected; ``func_deleted`` adds its own grade.
        ({"is_inline": True, "is_deleted": True}, False),
        # No body and no export: nothing defines it for the caller.
        ({"is_inline": False}, False),
    ],
)
def test_a_friend_that_is_an_ordinary_function_now(
    declared: dict[str, Any], quiet: bool
) -> None:
    def g(**extra: Any) -> Function:
        return Function(
            name="g",
            mangled="_Z1gRK1S",
            return_type="int",
            visibility=Visibility.PUBLIC,
            binary_exported_fact=Fact.present(False),
            **extra,
        )

    friend = g(is_inline=True, is_hidden_friend=True, hidden_friend_owner="S")
    old, new = (
        snap(
            MARK,
            functions=[f],
            types=[record("S")],
            from_headers=True,
            ast_producer="castxml",
        )
        for f in (
            friend,
            g(is_hidden_friend=False, hidden_friend_owner=None, **declared),
        )
    )
    (friend_change,) = (
        c
        for c in compare(old, new).changes
        if c.kind is ChangeKind.HIDDEN_FRIEND_REMOVED
    )
    demoted = friend_change.modulation_rule == "hidden_friend_removed.still_declared"
    assert demoted is quiet
