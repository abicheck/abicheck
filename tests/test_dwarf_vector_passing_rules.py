# SPDX-License-Identifier: Apache-2.0
"""Where a wide vector is passed, by type shape and target, without a compiler.

The expected places are the psABI rules written out by hand; the compilers
confirm them in ``test_dwarf_vector_passing.py``.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from abicheck.compare.declined_comparisons import declined_scope
from abicheck.compare.value_passing import diff_value_passing
from abicheck.dwarf_advanced import AdvancedDwarfMetadata
from abicheck.dwarf_utils import unit_producer
from abicheck.extract.dwarf_value_abi_trait import stated_traits
from abicheck.extract.dwarf_vector_passing import (
    DefinedPlaces,
    passing_parts,
    wide_vector,
)
from abicheck.model import AbiSnapshot


class _Die:
    def __init__(self, tag: str, *children: _Die, **attributes: object) -> None:
        self.tag = f"DW_TAG_{tag}"
        self.children = children
        self.attributes = {
            f"DW_AT_{name}": SimpleNamespace(value=value, form="DW_FORM_ref_sig8")
            for name, value in attributes.items()
        }

    def iter_children(self):
        return iter(self.children)


def _vector(width: int, **stated: object) -> _Die:
    count = _Die("subrange_type", count=width // 4)
    return _Die("array_type", count, GNU_vector=1, type=FLOAT, **stated)


def _member(target: _Die, **stated: object) -> _Die:
    return _Die("member", type=target, **stated)


def _struct(size: int, *children: _Die, tag: str = "structure_type") -> _Die:
    return _Die(tag, *children, byte_size=size)


FLOAT = _Die("base_type", byte_size=4)
# A signature names its target directly, so the entries need no offsets.
CU = SimpleNamespace(dwarfinfo=SimpleNamespace(get_DIE_by_sig8=lambda target: target))
WIDE = _vector(32)
ONE = _Die("array_type", _Die("subrange_type", upper_bound=0), type=WIDE)
TWO = _Die("array_type", _Die("subrange_type", upper_bound=1), type=WIDE)


@pytest.mark.parametrize(
    ("shape", "width"),
    [
        (WIDE, 32),
        (_vector(64), 64),
        (_vector(64, byte_size=64), 64),
        (_vector(16), None),
        (FLOAT, None),
        (None, None),
        (_Die("typedef", type=_Die("const_type", type=WIDE)), 32),
        (_Die("array_type", GNU_vector=1), None),
        (_struct(32, _member(WIDE)), 32),
        (_struct(32, _member(WIDE), tag="class_type"), 32),
        (_struct(32, _member(_struct(32, _member(WIDE)))), 32),
        (_struct(32, _member(ONE)), 32),
        # A plain array is never passed by value, and a static member is no part.
        (ONE, None),
        (_struct(32, _member(WIDE), _member(WIDE, external=1)), 32),
        (_struct(64, _member(TWO)), None),
        (_struct(64, _member(WIDE)), None),
        (_struct(64, _member(WIDE), _member(WIDE)), None),
        (_struct(32, _Die("inheritance", type=WIDE)), None),
        (_struct(32, _member(WIDE), tag="union_type"), None),
        (_struct(32), None),
        (_struct(32, _member(_Die("array_type", type=FLOAT))), None),
    ],
)
def test_only_a_type_that_is_one_wide_vector_travels_as_one(shape, width) -> None:
    assert wide_vector(shape, CU) == width


def test_a_type_that_refers_to_itself_ends() -> None:
    loop = _Die("typedef")
    loop.attributes["DW_AT_type"] = SimpleNamespace(value=loop, form="DW_FORM_ref_sig8")
    assert wide_vector(loop, CU) is None


GCC, CLANG = "GNU C17 13", "clang version 18 -grecord-command-line"


@pytest.mark.parametrize(
    ("arch", "producer", "slot", "trait", "parts"),
    [
        ("x64", f"{GCC} -march=x86-64", "ret", "@vector32", ["ret@vector:memory"]),
        ("x64", f"{GCC} -mavx -march=x86-64", "p7", "@vector32", ["p7@vector:register"]),
        ("x64", f"{GCC} -mavx -march=x86-64", "p7", "@vector64", ["p7@vector:memory"]),
        ("x64", GCC, "p0", "@vector32", ["p0@vector:unknown"]),
        (
            "x64",
            f"{GCC} -mavx512f -march=x86-64",
            "p0",
            "trivial@vector64",
            ["p0:trivial", "p0@vector:register"],
        ),
        ("x64", GCC, "p0", "nontrivial", ["p0:nontrivial"]),
        # i386 and Windows never move a structure.
        ("x86", f"{GCC} -mavx -march=i686", "p0", "trivial@vector32", ["p0:trivial"]),
        ("win64", f"{CLANG} -mavx", "p0", "trivial@vector32", ["p0:trivial"]),
        ("x86", f"{GCC} -march=i686", "p2", "@vector32", ["p2@vector:memory"]),
        # Every other parameter of this function is an integer.
        ("x64", f"{GCC} -mavx -march=x86-64", "p8", "@vector32", ["p8@vector:register"]),
        ("x86", f"{GCC} -march=i686 -mavx", "p3", "@vector32", ["p3@vector:register"]),
        ("win64", f"{CLANG} -mavx", "p3", "@vector32", ["p3@vector:register"]),
        ("win64", f"{CLANG} -mavx", "p4", "@vector32", ["p4@vector:memory"]),
        ("x86", CLANG, "p0", "@vector32", ["p0@vector:2 parts"]),
        ("x86", f"{CLANG} -mavx", "p0", "@vector64", ["p0@vector:2 parts"]),
        ("x86", CLANG, "p0", "@vector64", ["p0@vector:4 parts"]),
        ("win64", f"{CLANG} -mavx", "p0", "@vector32", ["p0@vector:register"]),
        ("win64", f"{GCC} -mavx -march=x86-64", "p0", "@vector32", []),
        ("aarch64", f"{GCC} -mavx", "p0", "@vector32", []),
    ],
)  # fmt: skip
def test_a_place_follows_the_target_and_the_switches(
    arch, producer, slot, trait, parts
) -> None:
    top = _Die("compile_unit", producer=producer.encode())
    cu = SimpleNamespace(get_top_DIE=lambda: top, dwarfinfo=CU.dwarfinfo)
    die = _function(*[INT] * 9)
    assert passing_parts(slot, trait, die, cu, arch) == parts


def _function(*types: _Die, **stated: object) -> _Die:
    parameters = (_Die("formal_parameter", type=t) for t in types)
    return _Die("subprogram", *parameters, **stated)


def _base(encoding: int, size: int) -> _Die:
    return _Die("base_type", encoding=encoding, byte_size=size)


INT, DOUBLE, LONG_DOUBLE = _base(5, 4), _base(4, 8), _base(4, 16)
PAIR = _struct(16, _member(DOUBLE), _member(DOUBLE))
BIG = _struct(24, _member(DOUBLE), _member(DOUBLE), _member(DOUBLE))
V16, V32, V64 = _vector(16), _vector(32), _vector(64)


@pytest.mark.parametrize(
    ("arch", "before", "place"),
    [
        ("x64", [DOUBLE] * 7, "register"),
        ("x64", [DOUBLE] * 8, "memory"),
        ("x64", [INT] * 20, "register"),
        ("x64", [V32] * 7, "register"),
        ("x64", [V32] * 8, "memory"),
        ("x64", [V16] * 8, "memory"),
        ("x64", [V64] * 20, "register"),  # built for AVX: in memory themselves
        ("x64", [BIG] * 20, "register"),
        ("x64", [_base(3, 8)] * 8, "memory"),  # _Complex float: one each
        ("x64", [PAIR] * 3, "register"),
        ("x64", [PAIR] * 4, "unknown"),  # a structure's own registers are not read
        ("x64", [LONG_DOUBLE] * 8, "unknown"),  # or a __float128
        ("x64", [DOUBLE] * 6 + [PAIR], "unknown"),
        ("x86", [DOUBLE] * 9, "register"),
        ("x86", [V32] * 2, "register"),
        ("x86", [V32] * 3, "memory"),
        ("x86", [PAIR] * 9, "register"),
    ],
)
def test_the_registers_left_decide_the_place(arch, before, place) -> None:
    top = _Die("compile_unit", producer=f"{GCC} -mavx -march=x86-64".encode())
    cu = SimpleNamespace(get_top_DIE=lambda: top, dwarfinfo=CU.dwarfinfo)
    slot = f"p{len(before)}"
    found = passing_parts(slot, "@vector32", _function(*before, V32), cu, arch)
    assert found == [f"{slot}@vector:{place}"]


@pytest.mark.parametrize("last_unit", ["definition", "declaration"])
def test_only_the_unit_with_the_code_places_a_vector(last_unit) -> None:
    """In either order, and for a member declared inside its class."""
    meta = AdvancedDwarfMetadata()
    declared = _function(declaration=1)
    declared.offset = 40
    member = _function(specification=30)
    member.attributes["DW_AT_specification"].form = "DW_FORM_ref4"

    def caller() -> None:
        unit = DefinedPlaces()
        for name in ("f", "m"):
            unit.record(meta, name, ["p0:trivial", "p0@vector:memory"], declared)
        unit.settle(meta)

    def definition() -> None:
        unit = DefinedPlaces()
        placed = ["p0:trivial", "p0@vector:register"]
        unit.record(meta, "f", placed, _function())
        unit.completes(member, SimpleNamespace(cu_offset=10))
        unit.record(meta, "m", placed, declared)
        unit.settle(meta)

    steps = [caller, definition]
    for step in steps if last_unit == "definition" else reversed(steps):
        step()
    assert meta.value_abi_traits == dict.fromkeys("fm", "p0:trivial")
    assert meta.vector_places == dict.fromkeys("fm", "p0@vector:register")
    assert stated_traits(meta)["f"] == "p0:trivial|p0@vector:register"


def test_definitions_that_disagree_leave_the_place_unknown() -> None:
    meta = AdvancedDwarfMetadata()
    for place in ("register", "memory", "register"):
        DefinedPlaces().record(meta, "f", [f"p10@vector:{place}"], _function())
    assert meta.vector_places == {"f": "p10@vector:unknown"}
    assert meta.value_abi_traits == {}


@pytest.mark.parametrize(
    ("old", "new", "declined"),
    [
        ("p0@vector:memory", "p0@vector:unknown", ["f"]),
        ("p0@vector:unknown", "p0@vector:unknown", ["f"]),
        ("p0@vector:memory", "p0@vector:register", []),
        ("p0@vector:unknown", None, []),
    ],
)
def test_a_function_with_an_open_place_is_declined(old, new, declined) -> None:
    def side(name: str, trait: str | None) -> AbiSnapshot:
        snap = AbiSnapshot(library="l", version="1")
        if trait is not None:
            snap.declarations.debug_advanced = AdvancedDwarfMetadata(
                vector_places={"f": trait, f"only_{name}": "p0@vector:unknown"}
            )
        return snap

    with declined_scope() as found:
        diff_value_passing(side("old", old), side("new", new))
    assert [d.entity for d in found] == declined


@pytest.mark.parametrize(
    ("stated", "text"),
    [
        ({}, ""),
        ({"producer": b"clang", "APPLE_flags": b"-mavx"}, "clang -mavx"),
        ({"APPLE_flags": "-mavx"}, "-mavx"),
        # Damaged debug info: a number is no compiler and no switch.
        ({"producer": 7}, ""),
        ({"producer": b"clang", "APPLE_flags": 7}, "clang"),
        ({"producer": None, "APPLE_flags": b"-mavx"}, "-mavx"),
    ],
)
def test_only_text_names_a_compiler(stated, text) -> None:
    assert unit_producer(_Die("compile_unit", **stated)) == text
