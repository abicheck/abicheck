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
from abicheck.extract.dwarf_vector_passing import passing_parts, wide_vector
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
        ("x64", f"{GCC} -mavx -march=x86-64", "p8", "@vector32", []),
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
        ("x86", f"{GCC} -march=i686", "p3", "@vector32", []),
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
    cu = SimpleNamespace(get_top_DIE=lambda: top)
    assert passing_parts(slot, trait, cu, arch) == parts


@pytest.mark.parametrize(
    ("old", "new", "declined"),
    [
        ("p0@vector:memory", "p0@vector:unknown", ["f"]),
        ("p0@vector:unknown", "p0@vector:unknown", ["f"]),
        ("p0@vector:memory", "p0@vector:register", []),
        ("p0:trivial", None, []),
    ],
)
def test_a_function_with_an_open_place_is_declined(old, new, declined) -> None:
    def side(name: str, trait: str | None) -> AbiSnapshot:
        snap = AbiSnapshot(library="l", version="1")
        if trait is not None:
            snap.declarations.debug_advanced = AdvancedDwarfMetadata(
                value_abi_traits={"f": trait, f"only_{name}": "p0@vector:unknown"}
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
