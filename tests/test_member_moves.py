# SPDX-License-Identifier: Apache-2.0
"""Members that keep their bytes under a changed declaration.

Bug class ``classification.source_only_change_scored_as_binary_break``:
``void *reserved[4]`` becoming a member and ``reserved[3]``, and an anonymous
union gaining a name, were scored as removed members.

The oracle for reserved storage is the platform's own C layout, computed by
the standard library's ``ctypes``: an edit uses reserved storage when every
other member keeps its offset and each new one lies in the bytes the reserved
member had. The domain is every sequence of up to three new members, for three
ways to reserve sixteen bytes.
"""

from __future__ import annotations

import ctypes
import itertools

import pytest

from abicheck.checker import compare
from abicheck.checker_policy import ChangeKind, Verdict
from abicheck.model import (
    AbiSnapshot,
    Fact,
    Function,
    Param,
    RecordType,
    ScopeOrigin,
    TypeField,
    Visibility,
)
from abicheck.model.abi_fundamental import (
    AbiFundamental,
    FundamentalEncoding,
    Indirection,
)
from abicheck.model.entities import EmbeddedAggregate, EmbeddedAggregateMember

_LAYOUT = {
    "int": ctypes.c_int,
    "long long": ctypes.c_longlong,
    "double": ctypes.c_double,
    "void *": ctypes.c_void_p,
    "int (*)(int)": ctypes.c_void_p,
    "char[4]": ctypes.c_char * 4,
}
_RESERVES = {
    "void *[2]": ctypes.c_void_p * 2,
    "int[4]": ctypes.c_int * 4,
    "char[16]": ctypes.c_char * 16,
}
_REST = {
    "void *[1]": ctypes.c_void_p * 1,
    "int[2]": ctypes.c_int * 2,
    "char[8]": ctypes.c_char * 8,
}
_TYPES = {**_LAYOUT, **_RESERVES, **_REST}


def _header_record(**parts) -> RecordType:
    return RecordType(**parts, source_header="v.h", origin=ScopeOrigin.PUBLIC_HEADER)


#: The library takes the record, so its declaration is part of the contract.
_USE = Function(
    name="use",
    mangled="use",
    return_type="int",
    params=[Param(name="v", type="struct S *")],
    visibility=Visibility.PUBLIC,
    is_extern_c=True,
)


def _fact(spelling: str) -> Fact | None:
    size = ctypes.sizeof(_TYPES[spelling])
    if "[" in spelling:
        return None
    if "*" in spelling:
        fact = AbiFundamental(
            FundamentalEncoding.UNSIGNED, size, size, 0, Indirection.POINTER
        )
    elif spelling == "double":
        fact = AbiFundamental(FundamentalEncoding.FLOAT, size, size)
    else:
        fact = AbiFundamental(FundamentalEncoding.SIGNED, size, size)
    return Fact.present(fact)


def _struct(members: list[tuple[str, str]]) -> tuple[type, RecordType]:
    layout = type(
        "S", (ctypes.Structure,), {"_fields_": [(n, _TYPES[t]) for n, t in members]}
    )
    record = _header_record(
        name="S",
        kind="struct",
        size_bits=ctypes.sizeof(layout) * 8,
        alignment_bits=ctypes.alignment(layout) * 8,
        fields=[
            TypeField(
                name=n,
                type=t,
                offset_bits=getattr(layout, n).offset * 8,
                type_abi_fact=_fact(t),
            )
            for n, t in members
        ],
    )
    return layout, record


def _compare(old: RecordType, new: RecordType):
    return compare(
        *(
            AbiSnapshot(
                library="l", version=v, types=[t], functions=[_USE], from_headers=True
            )
            for v, t in (("1", old), ("2", new))
        )
    )


def _uses_only_the_reserve(old: type, new: type, added: list[str]) -> bool:
    if ctypes.sizeof(old) != ctypes.sizeof(new):
        return False
    if any(getattr(old, n).offset != getattr(new, n).offset for n in ("head", "tail")):
        return False
    start = old.reserved.offset
    end = start + old.reserved.size
    places = [getattr(new, n) for n in added]
    if hasattr(new, "reserved"):
        places.append(new.reserved)
    return all(start <= p.offset and p.offset + p.size <= end for p in places)


@pytest.mark.parametrize(("reserve", "rest"), list(zip(_RESERVES, _REST)))
def test_reserved_storage_put_to_use(reserve: str, rest: str) -> None:
    old, before = _struct([("head", "void *"), ("reserved", reserve), ("tail", "int")])
    seen = {True: 0, False: 0}
    for count in (1, 2, 3):
        for types in itertools.product(_LAYOUT, repeat=count):
            for left in ([], [("reserved", rest)]):
                members = [(f"new{i}", t) for i, t in enumerate(types)]
                added = [n for n, _ in members]
                new, after = _struct(
                    [("head", "void *"), *members, *left, ("tail", "int")]
                )
                result = _compare(before, after)
                fits = _uses_only_the_reserve(old, new, added)
                seen[fits] += 1
                used = {
                    c.new_value
                    for c in result.changes
                    if c.kind is ChangeKind.USED_RESERVED_FIELD
                }
                start = old.reserved.offset
                for name in used:
                    place = getattr(new, name)
                    assert start <= place.offset < start + old.reserved.size
                if not fits:
                    assert result.verdict is Verdict.BREAKING, (types, left)
                elif "double" not in types:
                    # A double could move the record to a vector register.
                    assert used == set(added), (types, left)
                    assert len(result.changes) == len(added), (types, left)
                    assert result.verdict in (
                        Verdict.COMPATIBLE,
                        Verdict.COMPATIBLE_WITH_RISK,
                    )
    assert min(seen.values()) > 10


def _nested(outer: str | None, inner: list[tuple[str, str, int]], kind: str):
    """``struct S { int id; <kind> { inner } <outer>; }``."""
    head = TypeField(name="id", type="int", offset_bits=0)
    if outer is None:
        fields = [TypeField(name=n, type=t, offset_bits=o) for n, t, o in inner]
        shapes = None
    else:
        fields = [
            TypeField(name=outer, type=f"{kind} (unnamed)", offset_bits=inner[0][2])
        ]
        shapes = {
            outer: EmbeddedAggregate(
                kind, tuple(EmbeddedAggregateMember(n, t, None) for n, t, _ in inner)
            )
        }
    return _header_record(
        name="S",
        kind="struct",
        size_bits=96,
        fields=[head, *fields],
        embedded_aggregates=shapes,
    )


_UNION = [("n", "int", 32), ("w", "float", 32)]
_STRUCT = [("n", "int", 32), ("w", "float", 64)]


@pytest.mark.parametrize(
    ("kind", "inner"), (("union", _UNION), ("struct", _STRUCT)), ids=("union", "struct")
)
def test_naming_an_anonymous_member_renames_what_is_in_it(kind, inner) -> None:
    flat, named = _nested(None, inner, kind), _nested("u", inner, kind)
    for old, new, pairs in (
        (flat, named, {("n", "u.n"), ("w", "u.w")}),
        (named, flat, {("u.n", "n"), ("u.w", "w")}),
    ):
        result = _compare(old, new)
        assert {c.kind for c in result.changes} == {ChangeKind.FIELD_RENAMED}
        assert {(c.old_value, c.new_value) for c in result.changes} == pairs
        assert result.verdict is Verdict.API_BREAK


@pytest.mark.parametrize(
    "moved",
    (
        [("n", "unsigned int", 32), ("w", "float", 32)],
        [("n", "int", 64), ("w", "float", 64)],
    ),
    ids=("retyped", "elsewhere"),
)
def test_a_member_that_changed_is_no_rename(moved) -> None:
    result = _compare(_nested(None, _UNION, "union"), _nested("u", moved, "union"))
    assert result.verdict is Verdict.BREAKING
    assert ("n", "u.n") not in {(c.old_value, c.new_value) for c in result.changes}


def test_a_member_behind_a_retyped_one_has_no_certain_place() -> None:
    """``struct { short n; float w; } __attribute__((packed))`` puts ``w`` at 6,
    not where the old ``int n`` had left it."""
    packed = [("n", "short", 32), ("w", "float", 48)]
    result = _compare(_nested(None, _STRUCT, "struct"), _nested("u", packed, "struct"))
    assert result.verdict is Verdict.BREAKING
    assert ChangeKind.FIELD_RENAMED not in {c.kind for c in result.changes}
