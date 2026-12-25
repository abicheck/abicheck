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

from abicheck.checker import compare
from abicheck.cli import main
from abicheck.compare.base_class_diff import primary_bases
from abicheck.compare.vtable_order import only_declaration_order_differs
from abicheck.model import AbiSnapshot, Fact, Function, RecordType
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
    assert (ancestor in primary_bases("c::D", types)) is reaches


def _slots(index: dict[str, int | None]) -> dict[str, Function]:
    return {
        name: Function(
            name=name, mangled=name, return_type="void", is_virtual=True, vtable_index=i
        )
        for name, i in index.items()
    }


DTOR = "_ZN1c1DD4Ev"


@pytest.mark.parametrize(
    ("before", "after", "inherited", "same"),
    [
        # The stated slots agree and the destructor's is the base's own.
        ((0, 1, None), (0, 1, None), True, True),
        # Every slot stated: nothing is left to infer.
        ((0, 1, 2), (0, 1, 2), False, True),
        # A destructor the class introduces can move past inherited slots.
        ((0, 1, None), (0, 1, None), False, False),
        ((0, 1, None), (2, 3, None), True, False),
        ((0, 1, 2), (1, 0, 2), True, False),
        # Only a destructor's slot may be inferred.
        ((0, None, None), (0, None, None), True, False),
    ],
)
@pytest.mark.parametrize("dtor", [DTOR, "~D"])
def test_a_reorder_is_judged_by_the_slots(before, after, inherited, same, dtor) -> None:
    names = ("a", "b", dtor)
    old, new = [*names], [dtor, "a", "b"]
    base = _record("a::V")
    if inherited:
        base.vtable_fact = Fact.present(["_ZN1a1VD4Ev"])
    types = {r.name: r for r in (_record("c::D", "a::V"), base)}
    funcs = [_slots(dict(zip(names, side, strict=True))) for side in (before, after)]
    judged = only_declaration_order_differs("c::D", old, new, *funcs, types, types)
    assert judged is same
    # An added entry is not a reorder, whatever the slots say.
    assert not only_declaration_order_differs(
        "c::D", old, [*new, "c"], *funcs, types, types
    )


@pytest.mark.parametrize("inherited", [True, False])
def test_the_comparison_reports_only_a_reorder_that_can_move_a_slot(inherited) -> None:
    def side(order: list[str]) -> AbiSnapshot:
        base = _record("a::V")
        if inherited:
            base.vtable_fact = Fact.present(["_ZN1a1VD4Ev"])
        derived = _record("c::D", "a::V")
        derived.vtable_fact = Fact.present(order)
        return AbiSnapshot(
            library="libx.so",
            version="1",
            types=[derived, base],
            functions=[*_slots({"_ZN1c1D1fEv": 2, "_ZN1c1D1gEv": 3}).values()],
        )

    order = ["_ZN1c1D1fEv", "_ZN1c1D1gEv", DTOR]
    result = compare(side(order), side([DTOR, *order[:2]]))
    kinds = {c.kind.value for c in result.changes}
    assert ("type_vtable_changed" in kinds) is not inherited


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF and DWARF")
@pytest.mark.parametrize("cxx", ["g++", "clang++"])
def test_a_moved_destructor_of_its_own_is_reported(tmp_path: Path, cxx: str) -> None:
    """``a`` keeps slot 3 while the destructor moves from 1 to 4."""
    if shutil.which(cxx) is None:
        pytest.skip(f"requires {cxx}")
    bodies = {
        "old": "struct B { virtual void f(); };"
        "struct D : B { virtual ~D(); virtual void a(); };",
        "new": "struct B { virtual void f(); virtual void g(); virtual void h(); };"
        "void B::g() {} void B::h() {}"
        "struct D : B { virtual void a(); virtual ~D(); };",
    }
    libs = []
    for name, body in bodies.items():
        src = tmp_path / f"{name}.cpp"
        src.write_text(f"{body}\nvoid B::f() {{}} void D::a() {{}} D::~D() {{}}\n")
        libs.append(str(tmp_path / f"lib{name}.so"))
        cmd = [cxx, "-g", "-shared", "-fPIC", str(src), "-o", libs[-1]]
        subprocess.run(cmd, check=True)
    out = tmp_path / "report.json"
    CliRunner().invoke(main, ["compare", *libs, "-o", f"json={out}"])
    changes = json.loads(out.read_text(encoding="utf-8"))["changes"]
    assert "D" in {c["symbol"] for c in changes if c["kind"] == "type_vtable_changed"}


@pytest.mark.known_gap_canary
@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF and DWARF")
def test_a_slot_moved_by_a_new_primary_base_is_named_only_without_headers(
    tmp_path: Path,
) -> None:
    """Without its field the virtual base is nearly empty and becomes primary,
    which moves the derived class's own virtual from slot 0 to 1."""
    if shutil.which("g++") is None or shutil.which("castxml") is None:
        pytest.skip("requires g++ and castxml")
    sides = {}
    for name, member in (("old", " bool m;"), ("new", "")):
        header = tmp_path / f"{name}.hpp"
        header.write_text(
            f"struct B {{ virtual int f(long long);{member} }};\n"
            "struct D : virtual B { virtual int g(long); };\n"
        )
        src = tmp_path / f"{name}.cpp"
        src.write_text(
            f'#include "{name}.hpp"\n'
            "int B::f(long long) { return 0; }\nint D::g(long) { return 0; }\n"
        )
        lib = tmp_path / f"lib{name}.so"
        cmd = ["g++", "-g", "-shared", "-fPIC", str(src), "-o", str(lib)]
        subprocess.run(cmd, check=True)
        sides[name] = (str(lib), f"{name}={header}")
    libs = [lib for lib, _ in sides.values()]
    headers = [arg for _, spec in sides.values() for arg in ("--header", spec)]
    named = {}
    for lane, extra in (("debug", []), ("headers", headers)):
        out = tmp_path / f"{lane}.json"
        CliRunner().invoke(main, ["compare", *libs, *extra, "-o", f"json={out}"])
        report = json.loads(out.read_text(encoding="utf-8"))
        assert report["verdict"] == "BREAKING"
        named[lane] = "_ZN1D1gEl" in {
            c["symbol"] for c in report["changes"] if c["kind"] == "type_vtable_changed"
        }
    assert named == {"debug": True, "headers": False}
