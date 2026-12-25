"""An override that only moved in its class body moves no vtable slot.

DWARF lists the virtuals a class declares in source order. An implicit
destructor is written last, an explicit one where it is declared, and both take
the slot the base's destructor has. Told apart by leaf names, a base in another
namespace was not recognised as one and the move read as BREAKING.

The oracle is the Itanium C++ ABI (2.5.2): a function that overrides one of the
primary base takes that slot, wherever the class body declares it.
"""

from __future__ import annotations

import itertools
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.compare.base_class_diff import primary_base_chain_reaches
from abicheck.diff_types_vtable import _only_declaration_order_differs
from abicheck.model import Fact, Function, RecordType
from abicheck.model.entities import DirectBase

_BASES = """
namespace a { struct V { virtual int v() = 0; virtual ~V() {} }; }
namespace b { struct V { int plain; }; struct Mid : a::V { virtual int m() = 0; }; }
namespace c {
"""
#: How the class reaches the virtual destructor it overrides.
_HEADS = {
    "direct": ("a::V", "int v() override;"),
    "through_a_middle_class": ("b::Mid", "int v() override; int m() override;"),
    "after_a_plain_base": ("b::V, b::Mid", "int v() override; int m() override;"),
}


def _library(tmp: Path, name: str, cxx: str, head: str, dtor_first: bool | None) -> str:
    base, methods = _HEADS[head]
    order = {
        None: methods,
        True: f"~D(); {methods}",
        False: f"{methods} ~D();",
    }[dtor_first]
    text = f"{_BASES}struct D : {base} {{ D(); {order} }};\nD::D() {{}}\n"
    if dtor_first is not None:
        text += "D::~D() {}\n"
    text += "int D::v() { return 1; }\n"
    if "m()" in methods:
        text += "int D::m() { return 2; }\n"
    src = tmp / f"{name}.cpp"
    src.write_text(text + "}\n", encoding="utf-8")
    lib = tmp / f"lib{name}.so"
    subprocess.run(
        [cxx, "-g", "-shared", "-fPIC", str(src), "-o", str(lib)], check=True
    )
    return str(lib)


def _vtable_kinds(tmp: Path, *libs: str) -> set[str]:
    out = tmp / "report.json"
    result = CliRunner().invoke(main, ["compare", *libs, "-o", f"json={out}"])
    assert result.exit_code in (0, 1, 4), result.output
    changes = json.loads(out.read_text(encoding="utf-8"))["changes"]
    return {c["kind"] for c in changes if "vtable" in c["kind"]}


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF and DWARF")
@pytest.mark.parametrize("cxx", ["g++", "clang++"])
@pytest.mark.parametrize("head", _HEADS)
def test_a_declared_destructor_keeps_its_inherited_slot(
    tmp_path: Path, cxx: str, head: str
) -> None:
    if shutil.which(cxx) is None:
        pytest.skip(f"requires {cxx}")
    libs = {
        order: _library(tmp_path, f"d{i}", cxx, head, order)
        for i, order in enumerate((None, True, False))
    }
    for old, new in itertools.permutations(libs.values(), 2):
        assert _vtable_kinds(tmp_path, old, new) == set(), (old, new)


def _record(name: str, *bases: str, dynamic: bool = True, virtual: bool = False):
    return RecordType(
        name=name,
        kind="struct",
        vtable=[f"{name}::f"] if dynamic else [],
        cxx_direct_bases_fact=Fact.present(
            tuple(DirectBase(b, virtual, "public") for b in bases)
        ),
    )


@pytest.mark.parametrize(
    ("records", "ancestor", "reaches"),
    [
        ([_record("c::D", "a::V"), _record("a::V")], "a::V", True),
        # The same leaf in another namespace is another class.
        ([_record("c::D", "a::V"), _record("a::V"), _record("b::V")], "b::V", False),
        # The first dynamic base is the primary one.
        (
            [
                _record("c::D", "a::P", "a::V"),
                _record("a::P", dynamic=False),
                _record("a::V"),
            ],
            "a::V",
            True,
        ),
        # A later dynamic base's virtuals get slots of their own when overridden.
        (
            [_record("c::D", "a::V", "b::W"), _record("a::V"), _record("b::W")],
            "b::W",
            False,
        ),
        ([_record("c::D", "a::V", virtual=True), _record("a::V")], "a::V", False),
        # Nothing recorded, and a cycle in a damaged snapshot.
        ([RecordType(name="c::D", kind="struct")], "a::V", False),
        ([_record("c::D", "a::V"), _record("a::V", "c::D")], "z::Z", False),
    ],
)
def test_only_a_primary_base_shares_its_slots(records, ancestor, reaches) -> None:
    types = {r.name: r for r in records}
    assert primary_base_chain_reaches("c::D", ancestor, types) is reaches


def _slots(**index: int | None) -> dict[str, Function]:
    return {
        name: Function(
            name=name, mangled=name, return_type="void", is_virtual=True, vtable_index=i
        )
        for name, i in index.items()
    }


@pytest.mark.parametrize(
    ("before", "after", "same"),
    [
        # The compiler's slots agree; only the source order was swapped.
        ({"a": 0, "b": 1, "dtor": None}, {"a": 0, "b": 1, "dtor": None}, True),
        ({"a": 0, "b": 1, "dtor": 2}, {"a": 0, "b": 1, "dtor": 2}, True),
        # A destructor new to the table and declared first pushes the rest on.
        ({"a": 0, "b": 1, "dtor": None}, {"a": 2, "b": 3, "dtor": None}, False),
        ({"a": 0, "b": 1, "dtor": 2}, {"a": 1, "b": 0, "dtor": 2}, False),
        # Two entries without a slot could have traded places.
        ({"a": 0, "b": None, "dtor": None}, {"a": 0, "b": None, "dtor": None}, False),
        ({"a": 0, "b": 1, "dtor": 2}, {"a": 0, "b": None, "dtor": None}, False),
    ],
)
def test_a_reorder_is_judged_by_the_recorded_slots(before, after, same) -> None:
    old, new = ["a", "b", "dtor"], ["dtor", "a", "b"]
    assert (
        _only_declaration_order_differs(old, new, _slots(**before), _slots(**after))
        is same
    )
    # An added entry is not a reorder, whatever the slots say.
    assert not _only_declaration_order_differs(
        old, [*new, "c"], _slots(**before), _slots(**after)
    )
