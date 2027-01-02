# SPDX-License-Identifier: Apache-2.0
"""Keep source and transport separate for scalar specializations."""

from __future__ import annotations

import shutil

import pytest

from abicheck.compare.cxx_scalar_storage import storage_matches
from abicheck.model import AbiSnapshot, EnumType, Fact
from abicheck.model.entities import RecordType, TypeField
from abicheck.model.lp64_scalars import lp64_scalar


def _side(typ="unsigned short", **changes):
    attrs = dict(
        kind="struct",
        name=f"Box<{typ}>",
        size_bits=16,
        alignment_bits=16,
        bases=[],
        virtual_bases=[],
        vtable=[],
        is_standard_layout=True,
        is_trivially_copyable=True,
        trivial_for_calls=True,
        fields=[TypeField("x", typ, 0)],
    )
    attrs.update(changes)
    return AbiSnapshot(
        library="l",
        version="1",
        language_profile="cpp",
        from_headers=True,
        types=[RecordType(**attrs)],
        enums=[EnumType("Byte", underlying_type="unsigned char")],
    )


def _box(t):
    return ("leaf", frozenset(), "record Box", (("leaf", frozenset(), t),))


@pytest.mark.parametrize(
    "attrs",
    [
        {},
        {"size_bits": 32},
        {"alignment_bits": 32},
        {"is_standard_layout": False},
        {"trivial_for_calls": None},
        {"trivial_for_calls": False},
        {"is_trivially_copyable": False},
        {"bases": ["Base"]},
        {"is_union": True},
        {"is_opaque": True},
        {"fields": []},
        {"fields": [TypeField("x", "unsigned short", 8)]},
        {"fields": [TypeField("x", "unsigned short", 0, is_bitfield=True)]},
        {"fields": [TypeField("x", "short", 0)]},
        {
            "fields": [
                TypeField(
                    "x",
                    "unsigned short",
                    0,
                    type_abi_fact=Fact.present(lp64_scalar("int")),
                )
            ]
        },
        {"name": "Other<unsigned short>"},
    ],
)
def test_only_identical_storage(attrs):
    old, new = _side("char16_t"), _side(**attrs)
    assert storage_matches(old, new, _box("char16_t"), _box("short unsigned")) is (
        not attrs
    )


@pytest.mark.parametrize("op", ["*", "&"])
def test_enum_payload(op):
    old, new = _side(), _side()
    cv = frozenset()
    a = (op, cv, ("leaf", cv, "enum Byte"))
    b = (op, cv, ("leaf", cv, "char unsigned"))
    assert storage_matches(old, new, a, b)
    assert not storage_matches(old, new, a, a)
    assert not storage_matches(old, new, a, (op, cv, ("leaf", cv, "char signed")))
    assert not storage_matches(
        old, new, a, (op, cv, ("leaf", {"const"}, "char unsigned"))
    )
    old.declarations.enums.append(EnumType("Byte"))
    assert not storage_matches(old, new, a, b)
    old.declarations.enums = [EnumType("Byte", is_scoped=True)]
    assert storage_matches(old, new, a, (op, cv, ("leaf", cv, "int")))
    old.declarations.enums = [EnumType("Byte")]
    assert not storage_matches(old, new, a, (op, cv, ("leaf", cv, "int")))


@pytest.mark.integration
@pytest.mark.parametrize("backend,family", [("castxml", "gcc"), ("clang", "clang")])
def test_actual_wrapper_transport(tmp_path, backend, family):
    from abiforge.model.api_variants.core import Pair
    from abiforge.run.api_variants import build, driver, judge, outcomes
    from abiforge.run.c_abi_l2 import native_glibc_version

    cc = driver(family, "c++17")
    if not native_glibc_version() or not cc or not shutil.which(backend):
        pytest.skip("needs Linux AMD64, compiler and header reader")

    def header(t):
        return (
            "template<class T> struct Box { T x; };\n"
            f'using Arg=Box<{t}>;\nextern "C" int read_box(Arg);'
        )

    for new, expected in (
        ("unsigned short", "API_BREAK"),
        ("unsigned char", "BREAKING"),
    ):
        pair = Pair(
            (header("char16_t"), header(new)),
            tuple(
                "int read_box(Arg a){return a.x;}\n" + f"int revision(){{return {i};}}"
                for i in (0, 1)
            ),
            "Box<char16_t> x{263}; r+=read_box(x);",
        )
        root = tmp_path / expected
        sides = [build(pair, i, root / str(i), cc, "c++17") for i in (0, 1)]
        assert sides[0].so.read_bytes() != sides[1].so.read_bytes()
        assert outcomes(pair, sides, root, family, cc, "c++17") == (
            "keeps" if new == "unsigned short" else "breaks",
            "rejects",
        )
        verdict, kinds = judge(sides, backend, None, "c++17")
        assert (verdict, "TYPEDEF_BASE_CHANGED" in kinds) == (expected, True), kinds


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    "kind",
    ["scoped", "variadic", "floating", "short", "ambiguous", "unscoped", "mixed"],
)
def test_integer_callback_shape(kind, reverse):
    a, b = _side(), _side()
    cv = frozenset()

    def function(arg, result="int", variadic=False):
        return ("*", cv, ("()", (("leaf", cv, arg),), variadic, ("leaf", cv, result)))

    x = function(
        "enum Mode", "float" if kind == "floating" else "int", kind == "variadic"
    )
    y = function("short" if kind == "short" else "int")
    a.declarations.enums = [EnumType("Mode", is_scoped=kind != "unscoped")]
    if kind == "ambiguous":
        a.declarations.enums.append(EnumType("Mode"))
    if kind == "mixed":
        b.language_profile = "c"
    if reverse:
        x, y, a, b = y, x, b, a
    assert storage_matches(a, b, x, y) is (kind == "scoped")
