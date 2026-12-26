# SPDX-License-Identifier: Apache-2.0
"""When one comparison may leave an unnamed record to another one."""

from __future__ import annotations

import itertools

import pytest

from abicheck.checker import compare
from abicheck.compare.unnamed_layout import (
    canonical_record_text,
    has_natural_layout,
    keeps_member_layout,
    member_content,
)
from abicheck.model import AbiSnapshot, Function, Param, RecordType, TypeField
from abicheck.model.aggregate_spelling import (
    member_type_spellings,
    record_type_spellings,
)
from abicheck.model.entities import EmbeddedAggregate, EmbeddedAggregateMember
from abicheck.model.resolved_type import FIELD_SLOT, slot_key

SIZES = {"int": 32, "float": 32, "short": 16, "char": 8}
_NAMES = "abc"
#: Every record of one or two members over a small domain, in every order.
SHAPES = [
    (kind, tuple(zip(names, types)))
    for kind in ("struct", "union")
    for count in (1, 2)
    for names in itertools.permutations(_NAMES, count)
    for types in itertools.product(SIZES, repeat=count)
]


def _places(shape, packed=False):
    """Name -> (bit offset, type), by the C layout rule, and the size."""
    kind, members = shape
    at = end = widest = 0
    places = {}
    for name, held in members:
        size = SIZES[held]
        align = 8 if packed else size
        widest = max(widest, align)
        start = 0 if kind == "union" else -(-at // align) * align
        places[name] = (start, held)
        at = start + size
        end = max(end, at)
    return places, -(-end // widest) * widest


def _text(shape, packed=False):
    places, size = _places(shape, packed)
    members = "".join(f"{n}:{at}:{t};" for n, (at, t) in places.items())
    return f"{shape[0]}[{size // 8}]{{{members}}}"


def _snapshot(version, shape, packed=False):
    places, _ = _places(shape, packed)
    held = EmbeddedAggregate(
        shape[0], tuple(EmbeddedAggregateMember(n, t, None) for n, t in shape[1])
    )
    record = RecordType(
        name="R",
        kind="struct",
        size_bits=256,
        fields=[TypeField("m", "<anon>", 0), TypeField("z", "int", 128)],
        embedded_aggregates={"m": held},
    )
    return AbiSnapshot(
        library="lib.so",
        version=version,
        functions=[
            Function(
                name="f", mangled="f", return_type="int", params=[Param("r", "R *")]
            )
        ],
        types=[record],
        resolved_slot_types={slot_key(FIELD_SLOT, "R", "m"): _text(shape, packed)},
    )


def _breaks(old, new):
    result = compare(_snapshot("1", *old), _snapshot("2", *new))
    return result.verdict.value == "BREAKING"


@pytest.mark.parametrize("before", SHAPES[::7], ids=str)
def test_a_known_member_that_moved_or_changed_is_a_break(before):
    """Oracle: the C layout rule over every record of the domain."""
    for after in SHAPES:
        if len(after[1]) < len(before[1]):
            continue
        old, size = _places(before)
        new, new_size = _places(after)
        missing = old.keys() - new.keys()
        if missing:
            continue  # a rename or a removal: `member_renames` decides
        moved = any(old[name] != new[name] for name in old)
        one = len(before[1]) == 1 and before[1] == after[1][:1]
        if not moved and (size, before[0]) != (new_size, after[0]):
            moved = True  # another extent, or another kind of record
        if one and before[0] == after[0] == "struct" and len(after[1]) > 1:
            moved = True  # an added member is a finding of its own
        assert _breaks((before,), (after,)) == moved, (before, after)


@pytest.mark.parametrize(
    "shape", [s for s in SHAPES if _places(s) != _places(s, True)][::5], ids=str
)
def test_a_layout_the_members_do_not_show_is_still_compared(shape):
    """``packed`` leaves every member's declaration as it was."""
    assert _breaks((shape,), (shape, True))
    assert _breaks((shape, True), (shape,))
    assert not _breaks((shape, True), (shape, True))


@pytest.mark.parametrize("name", list(_NAMES))
def test_a_union_has_no_order_at_any_depth(name):
    inner = [f"{name}:0:int;", "x:0:float;"]
    texts = {
        "{(int)->struct[4]{u:0:union[4]{" + "".join(order) + "};}*}*"
        for order in itertools.permutations(inner)
    }
    assert len(texts) == 2
    assert len({canonical_record_text(text) for text in texts}) == 1
    # A struct has one.
    swapped = ("struct{a::int;b::int;}", "struct{b::int;a::int;}")
    assert len({canonical_record_text(text) for text in swapped}) == 2


@pytest.mark.parametrize(
    ("before", "after", "kept"),
    [
        ("struct[8]{a:0:int;b:32:int;}", "struct[8]{a:0:int;c:32:int;}", True),
        ("struct[8]{a:0:int;b:32:int;}", "struct[8]{a:0:int;c:32:float;}", False),
        ("union[4]{a:0:int;}", "union[4]{b:0:char;a:0:int;}", True),
        ("union[4]{a:0:int;}", "union[8]{b:0:double;a:0:int;}", False),
        ("struct[4]{u:0:union[4]{a:0:int;};}*", "struct[4]{u:0:union[4]{a:0:int;c:0:char;};}*", True),
        ("struct[4]{a:0:int;}", "struct[4]{a:0:int;}*", False),
        ("struct{:5:int;b:4:int;}", "struct{:6:int;b:4:int;}", False),
        ("{(struct{a::int;}*)->int}*", "{(struct{a::float;}*)->int}*", False),
    ],
)  # fmt: skip
def test_keeping_the_layout(before, after, kept):
    assert keeps_member_layout(before, after) is kept


@pytest.mark.parametrize(
    ("text", "natural"),
    [
        ("struct[64/32]{a::char;b::int;}", True),  # CastXML: bits
        ("struct[40/8]{a::char;b::int;}", False),
        ("struct[8]{a:0:char;b:32:int;}*", True),  # DWARF: bytes
        ("struct[5]{a:0:char;b:8:int;}*", False),
        ("struct{a::char;b::int;}[2]", True),  # Clang: attributes only
        ("struct[packed]{a::char;b::int;}[2]", False),
        (None, False),
        ("T", False),
    ],
)
def test_only_a_stated_layout_equals_a_named_records(text, natural):
    record = RecordType(name="T", kind="struct", size_bits=64, alignment_bits=32)
    assert has_natural_layout(text, record) is natural


def test_the_content_of_a_member_nobody_read_is_unknown():
    shape = EmbeddedAggregate("struct", (EmbeddedAggregateMember("a", "Q *", None),))
    fields = [
        TypeField("read", "<anon>*", 0),
        TypeField("unread", "<anon>", 64),
        TypeField("named", "T", 128),
    ]
    record = RecordType(
        name="R", kind="struct", fields=fields, embedded_aggregates={"read": shape}
    )
    contents = [member_content(record, field) for field in fields]
    assert contents == ["struct { Q * a; }*", None, "T"]


def test_the_types_inside_an_unnamed_member_are_types_of_the_record():
    """At every depth, and never the name of a member."""
    nested = EmbeddedAggregateMember("in", "union { Inner deep; int i; }*", None)
    shape = EmbeddedAggregate(
        "struct", (EmbeddedAggregateMember("p", "Q *", None), nested)
    )
    record = RecordType(
        name="R",
        kind="struct",
        fields=[TypeField("m", "<anon>", 0)],
        bases=["Base"],
        embedded_aggregates={"m": shape},
    )
    assert list(member_type_spellings(record)) == ["<anon>", "Q *", "Inner", "int"]
    assert record_type_spellings(record)[-1] == "Base"
