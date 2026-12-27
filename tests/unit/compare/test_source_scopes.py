# SPDX-License-Identifier: Apache-2.0
"""The scope rows of a header's name table: what a caller may still write.

``tests/test_name_scopes_integration.py`` judges the same rules with a
compiler; these state a table and the answer C++ name lookup gives for it.
"""

from __future__ import annotations

import itertools
import json
from typing import Any

import pytest

from abicheck.checker import compare
from abicheck.checker_policy import Verdict
from abicheck.compare.declared_scopes import scope_lookup
from abicheck.compare.source_scopes import diff_source_scopes
from abicheck.diff_namespaces import detect_inline_namespace_version_bump
from abicheck.elf_metadata import ElfMetadata, ElfSymbol
from abicheck.model import (
    AbiSnapshot,
    EnumMember,
    EnumType,
    Function,
    RecordType,
    TypeField,
    Variable,
    Visibility,
    source_name_table as keys,
)
from abicheck.model.fact import Fact
from abicheck.model.identity import EntityId, EntityKind, Namespace

#: ``(name, old symbol, new symbol)`` of a function that left its scope. The
#: last three readers cannot tell a scope from, so nothing proves a kept name.
MOVED_AWAY = {
    "itanium": ("f", "_ZN1a1fEv", "_ZN1b1fEv"),
    "mach-o": ("f", "__ZN1a1fEv", "__ZN1b1fEv"),
    "msvc": ("f", "?f@a@@YAHXZ", "?f@b@@YAHXZ"),
    "literal": ('operator""_k', "_ZN1lli2_kEy", "_ZN1mli2_kEy"),
    "global literal renamed": ('operator""_k', "_Zli2_ky", "_Zli3_kmy"),
    "literal to global": ('operator""_k', "_ZN1lli2_kEy", "_Zli2_ky"),
    "msvc operator": ("operator+", "??Ha@@YAHXZ", "??Hb@@YAHXZ"),
    "msvc template": ("t", "??$t@H@a@@YAHH@Z", "??$t@H@b@@YAHH@Z"),
    "msvc literal": ('operator""_k', "??__K_k@l@@YAH_K@Z", "??__K_k@m@@YAH_K@Z"),
}

ACCESS = ("public", "protected", "private")


def snap(rows: dict[str, Any], **extra: Any) -> AbiSnapshot:
    table = {k: v if isinstance(v, str) else json.dumps(v) for k, v in rows.items()}
    table[keys.SCOPE_NAMES_MODELLED] = ""
    return AbiSnapshot(library="lib.so", version="1", cxx_source_names=table, **extra)


def identity(name: str) -> EntityId:
    *scope, leaf = name.split("::")
    return EntityId(tuple(map(Namespace, scope)), EntityKind.TYPE, leaf)


def record(name: str, *fields: tuple[str, str], bases: tuple[str, ...] = ()) -> Any:
    return RecordType(
        name=name.rpartition("::")[2],
        qualified_name=name if "::" in name else None,
        entity_id=identity(name),
        kind="struct",
        size_bits=32,
        alignment_bits=32,
        fields=[TypeField(name=f, type=t, offset_bits=0) for f, t in fields],
        bases=list(bases),
        virtual_bases=[],
        base_access_fact=Fact.present({base: "public" for base in bases}),
    )


def fn(name: str, mangled: str, *, exported: bool = False, **extra: Any) -> Function:
    return Function(
        name=name,
        mangled=mangled,
        return_type=extra.pop("returns", "int"),
        visibility=Visibility.PUBLIC,
        binary_exported_fact=Fact.present(exported),
        **extra,
    )


def found(old: AbiSnapshot, new: AbiSnapshot) -> list[tuple[str, str]]:
    return sorted((c.kind.value, c.symbol) for c in diff_source_scopes(old, new))


@pytest.mark.parametrize(("was", "now"), itertools.product(ACCESS, ACCESS))
@pytest.mark.parametrize("entity", ["record", "enum", "typedef", "template"])
def test_nested_type_access(was: str, now: str, entity: str) -> None:
    def side(access: str) -> AbiSnapshot:
        rows: dict[str, Any] = {}
        if access != "public":
            rows[f"{keys.NONPUBLIC_TYPE}W::T"] = access
        if entity == "record":
            return snap(rows, types=[record("W::T")])
        if entity == "enum":
            return snap(rows, enums=[EnumType(name="T", qualified_name="W::T")])
        if entity == "typedef":
            return snap(rows, typedefs_qualified={"W::T": "int"})
        return snap({**rows, f"{keys.TEMPLATE_CLASS}W::T": [[], []]})

    expected = {
        -1: [("type_access_widened", "W::T")],
        0: [],
        1: [("type_access_changed", "W::T")],
    }
    order = ACCESS.index(now) - ACCESS.index(was)
    assert found(side(was), side(now)) == expected[(order > 0) - (order < 0)]


def test_a_type_only_one_side_declares_has_no_access_change() -> None:
    private = snap({f"{keys.NONPUBLIC_TYPE}W::T": "private"})
    assert found(snap({}), private) == found(private, snap({})) == []


def test_without_scope_facts_nothing_is_concluded() -> None:
    known = snap({f"{keys.NONPUBLIC_TYPE}W::T": "private"}, types=[record("W::T")])
    unread = AbiSnapshot(
        library="lib.so",
        version="1",
        cxx_source_names={"x": ""},
        types=[record("W::T")],
    )
    assert scope_lookup(unread) is None
    assert found(unread, known) == found(known, unread) == []


def _c_function(*names: str, using: dict[str, list[str]] | None = None) -> AbiSnapshot:
    rows: dict[str, Any] = {
        f"{keys.C_LINKAGE_NAME}{name}": "f" for name in names if "::" in name
    }
    if rows and "f" in names:
        rows[f"{keys.C_LINKAGE_NAME}f"] = "f"
    for scope, targets in (using or {}).items():
        rows[f"{keys.SCOPE_NAME}{scope}"] = targets
    functions = [fn("f", "f", exported=True, is_extern_c=True)] if names else []
    return snap(rows, functions=functions)


@pytest.mark.parametrize(
    ("old", "new", "lost"),
    [
        (_c_function("a::f"), _c_function("f"), ["a::f"]),
        (_c_function("a::f"), _c_function("b::f"), ["a::f"]),
        (_c_function("f"), _c_function("a::f"), ["f"]),
        (_c_function("a::f", "b::f"), _c_function("b::f"), ["a::f"]),
        (_c_function("a::f"), _c_function("a::f", "f"), []),
        (_c_function("a::f"), _c_function("f", using={"a::f": ["f"]}), []),
        # The function itself went: its symbol is another detector's finding.
        (_c_function("a::f"), _c_function(), []),
    ],
)
def test_c_linkage_names(old: AbiSnapshot, new: AbiSnapshot, lost: list[str]) -> None:
    assert found(old, new) == [("using_declaration_removed", name) for name in lost]


def test_a_namespace_that_stops_being_inline_loses_its_short_names() -> None:
    functions = [fn("f", "_ZN1a2v11fEi", exported=True)]
    inline = snap({f"{keys.NAMESPACE_TYPES}a::v1": ""}, functions=functions)
    plain = snap({}, functions=functions)
    lost = [("using_declaration_removed", "a::v1")]
    assert found(inline, plain) == lost
    assert found(plain, inline) == []
    # A using-directive keeps every short name; one using-declaration, its own.
    directive = snap({f"{keys.USING_DIRECTIVE}a a::v1": ""}, functions=functions)
    assert found(inline, directive) == []
    one = snap({f"{keys.SCOPE_NAME}a::f": ["a::v1::f"]}, functions=functions)
    assert found(inline, one) == []
    two = [*functions, fn("g", "_ZN1a2v11gEi", exported=True)]
    old = snap({f"{keys.NAMESPACE_TYPES}a::v1": ""}, functions=two)
    new = snap({f"{keys.SCOPE_NAME}a::f": ["a::v1::f"]}, functions=two)
    assert found(old, new) == lost


# -- removals whose name still reaches the same entity


def _verdicts(old: AbiSnapshot, new: AbiSnapshot, kind: str) -> set[str]:
    return {
        "kept" if c.modulation_rule == "removed.name_kept" else "lost"
        for c in compare(old, new).changes
        if c.kind.value == kind
    }


@pytest.mark.parametrize("hops", [1, 2, 5])
@pytest.mark.parametrize("same", [True, False])
def test_a_moved_record_is_followed_through_its_aliases(hops: int, same: bool) -> None:
    names = ["a::S", *(f"n{i}::S" for i in range(hops))]
    rows = {
        f"{keys.SCOPE_NAME}{alias}": [target]
        for alias, target in itertools.pairwise(names)
    }
    old = snap({}, types=[record("a::S", ("x", "int"))])
    field = ("x", "int" if same else "unsigned int")
    new = snap(rows, types=[record(names[-1], field)])
    assert _verdicts(old, new, "type_removed") == {"kept" if same else "lost"}


@pytest.mark.parametrize("depth", [1, 2, 3])
@pytest.mark.parametrize("path", ["alias", "directive", "none"])
def test_a_name_is_reached_through_an_inline_namespace(depth: int, path: str) -> None:
    """``namespace v1 = v2;`` and ``namespace v1 { using namespace v2; }`` both
    keep ``v1::f`` when ``v2`` and the namespaces in it are inline."""
    home = "::".join(["lib::v2", *(f"n{i}" for i in range(1, depth))])
    parts = home.split("::")
    rows: dict[str, Any] = {
        f"{keys.NAMESPACE_TYPES}{'::'.join(parts[:end])}": []
        for end in range(2, len(parts) + 1)
    }
    rows[f"{keys.C_LINKAGE_NAME}{home}::f"] = "f"
    if path == "alias":
        rows[f"{keys.NAMESPACE_ALIAS}lib::v1"] = home
    elif path == "directive":
        rows[f"{keys.USING_DIRECTIVE}lib::v1 {home}"] = ""
    old = snap(
        {f"{keys.C_LINKAGE_NAME}lib::v1::f": "f"},
        functions=[fn("f", "f", is_extern_c=True)],
    )
    new = snap(rows, functions=[fn("f", "f", is_extern_c=True)])
    lost = [("using_declaration_removed", "lib::v1::f")]
    assert found(old, new) == (lost if path == "none" else [])


@pytest.mark.parametrize("alias", [True, False])
def test_a_replaced_version_of_a_c_function_is_recorded(alias: bool) -> None:
    """The move is always told. It costs a caller something without the alias."""

    def side(version: str, **more: Any) -> AbiSnapshot:
        rows = {
            f"{keys.NAMESPACE_TYPES}lib::{version}": [],
            f"{keys.C_LINKAGE_NAME}lib::{version}::f": "f",
        }
        return snap(rows | more, functions=[fn("f", "f", is_extern_c=True)])

    extra = {f"{keys.NAMESPACE_ALIAS}lib::v1": "lib::v2"} if alias else {}
    (change,) = diff_source_scopes(side("v1"), side("v2", **extra))
    assert (change.old_value, change.new_value) == ("lib::v1::f", "lib::v2::f")
    if alias:
        assert change.kind.value == "inline_namespace_version_bumped"
        assert change.effective_verdict is Verdict.COMPATIBLE
    else:
        assert change.kind.value == "using_declaration_removed"
        assert change.effective_verdict is None


def test_an_alias_cycle_ends() -> None:
    rows = {f"{keys.SCOPE_NAME}a::S": ["b::S"], f"{keys.SCOPE_NAME}b::S": ["a::S"]}
    lookup = scope_lookup(snap(rows))
    assert lookup is not None
    assert lookup.reached("a::S") <= {"a::S", "b::S"}


@pytest.mark.parametrize(
    ("change", "kept"),
    [
        ({}, True),
        ({"returns": "long"}, False),
        ({"is_const": True}, False),
        ({"is_deleted": True}, False),
        ({"is_static": True}, False),
    ],
)
def test_a_moved_inline_function(change: dict[str, Any], kept: bool) -> None:
    old = snap({}, functions=[fn("f", "_ZN1a1fEv")])
    new = snap(
        {f"{keys.SCOPE_NAME}a::f": ["b::f"]}, functions=[fn("f", "_ZN1b1fEv", **change)]
    )
    expected = {"kept" if kept else "lost"}
    assert _verdicts(old, new, "inline_function_removed") == expected


def test_a_moved_exported_function_still_breaks() -> None:
    def side(rows: dict[str, Any], symbol: str) -> AbiSnapshot:
        elf = ElfMetadata(symbols=[ElfSymbol(name=symbol)])
        return snap(rows, functions=[fn("f", symbol, exported=True)], elf=elf)

    old = side({}, "_ZN1a1fEv")
    new = side({f"{keys.SCOPE_NAME}a::f": ["b::f"]}, "_ZN1b1fEv")
    assert compare(old, new).verdict.value == "BREAKING"


@pytest.mark.parametrize("name,before,after", MOVED_AWAY.values(), ids=MOVED_AWAY)
def test_a_function_that_left_its_scope_is_lost(
    name: str, before: str, after: str
) -> None:
    """Two symbols that share a leaf, or whose scope is unread, are two names."""
    leaf = 'operator""_km' if "_km" in after else name
    old, new = (
        snap({}, functions=[fn(name, before)]),
        snap({}, functions=[fn(leaf, after)]),
    )
    assert _verdicts(old, new, "inline_function_removed") == {"lost"}


@pytest.mark.parametrize(
    "rows,after,answers",
    [
        ({f"{keys.NAMESPACE_TYPES}l::v": ""}, "_ZN1l1vli2_kEy", {"kept"}),
        ({}, "_ZN1l1vli2_kEy", {"lost"}),
        # The name is still offered where it was, so nothing was removed.
        ({f"{keys.USING_DIRECTIVE}l m": ""}, "_ZN1mli2_kEy", set()),
    ],
)
def test_a_literal_operator_moves_like_any_function(
    rows: dict[str, Any], after: str, answers: set[str]
) -> None:
    old = snap({}, functions=[fn('operator""_k', "_ZN1lli2_kEy")])
    new = snap(rows, functions=[fn('operator""_k', after)])
    assert _verdicts(old, new, "inline_function_removed") == answers


@pytest.mark.parametrize(
    "before,after",
    [
        ("_ZN1aL1kE", "_ZN1bL1kE"),
        ("?k@a@@3HB", "?k@b@@3HB"),
        ("?k@?A0x1@a@@3HB", "?k@?A0x1@b@@3HB"),
    ],
)
def test_a_variable_that_left_its_scope_is_lost(before: str, after: str) -> None:
    def side(symbol: str) -> AbiSnapshot:
        variable = Variable(
            name="k",
            mangled=symbol,
            type="int",
            is_const=True,
            value="1",
            binary_exported_fact=Fact.present(False),
        )
        return snap({}, variables=[variable])

    assert _verdicts(side(before), side(after), "var_removed") == {"lost"}


def test_moved_enumeration_values_must_agree() -> None:
    def enum(name: str, value: int) -> EnumType:
        leaf = name.rpartition("::")[2]
        members = [EnumMember(name="x", value=value)]
        return EnumType(
            name=leaf,
            qualified_name=name,
            entity_id=identity(name),
            members=members,
            is_scoped=True,
        )

    old = snap({}, enums=[enum("a::E", 1)])
    for value, answer in ((1, "kept"), (2, "lost")):
        rows = {f"{keys.SCOPE_NAME}a::E": ["b::E"]}
        new = snap(rows, enums=[enum("b::E", value)])
        assert _verdicts(old, new, "type_removed") == {answer}


@pytest.mark.parametrize(
    ("old", "new", "gone"),
    [
        ({1}, {1, 2}, None),
        ({1, 2}, {1, 2, 3}, None),
        ({1}, {2}, 1),
        ({1, 2}, {2, 3}, 1),
        ({1, 2}, {3}, 2),
    ],
)
def test_only_a_version_that_is_gone_was_replaced(
    old: set[int], new: set[int], gone: int | None
) -> None:
    """A version kept beside its successor still serves its old clients."""

    def side(versions: set[int]) -> AbiSnapshot:
        functions = [
            fn("sort", f"_ZN2ns3_V{v}4sortEv", exported=True) for v in sorted(versions)
        ]
        return snap({}, functions=functions)

    changes = detect_inline_namespace_version_bump(side(old), side(new))
    assert [c.old_value for c in changes] == (
        [] if gone is None else [f"ns::_V{gone}::sort()"]
    )
