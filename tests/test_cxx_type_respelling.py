# SPDX-License-Identifier: Apache-2.0
"""A C++ slot respelled to the same type is not a type change.

The oracle is ``std::is_same`` as g++ answers it, for every pair of a list of
spellings and in every kind of slot: the old release writes one spelling, the
new release the other.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from itertools import combinations
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.compare.cxx_type_identity import CxxTypeNames, Scope, Slot, scope_of
from abicheck.compile_context import CompileContext
from abicheck.model import AbiSnapshot
from abicheck.model.entities import RecordType
from abicheck.workflows.dump.native import run_dump

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="ELF libraries")

#: ``Num``, ``Rec`` and ``Ptr`` name different types in different scopes, and
#: ``Item`` reaches the class only through its base.
_TYPES = """
#include <stddef.h>
#include <stdint.h>
typedef int Num; typedef long Item; struct Rec { char c; };
namespace ns {
  typedef long Num; typedef int Int; typedef Int Alias; using UInt = unsigned;
  struct Rec { int a; long b; }; typedef Rec RecA; typedef Rec *RecP;
  typedef const Rec *CRecP; typedef int *Ptr; enum Mode { on }; typedef Mode ModeA;
  template <class T, int N = 2> struct Box { T t[N]; };
  typedef Box<int> BoxI; template <class T> using Same = T;
  typedef int (*Cb)(Rec, Int);
  namespace in { struct Rec { double d; }; typedef Rec RecA2; }
  struct Base { typedef short Item; };
}
"""
SPELLINGS = [
    *("int", "signed", "long", "long int", "short", "size_t", "unsigned long"),
    *("Num", "::Num", "ns::Num", "Item", "::Item", "Own", "K::Own", "ns::K::Own"),
    *("Int", "ns::Alias", "UInt", "unsigned int", "uint32_t", "char16_t"),
    *("Rec *", "ns::Rec *", "::Rec *", "in::Rec *", "in::RecA2 *", "RecA *"),
    *("RecP", "CRecP", "const Rec *", "RecA const *", "struct Rec *"),
    *("Ptr", "int *", "Int *", "int **", "Ptr *", "const Ptr *", "const int *"),
    *("Rec", "RecA", "::Rec", "in::RecA2", "Mode", "ModeA", "ModeA *", "Mode *"),
    *("Box<int>", "Box<Int>", "BoxI", "Box<int, 3>", "Box<Num>"),
    *("Box<long>", "Box<Rec *>", "Box<RecP>", "Box<::Rec *>", "Same<int>"),
    *("const Rec &", "const RecA &", "Rec &", "Rec &&", "const ns::Rec &"),
    *("Cb", "Cb *", "const Cb &", "const int *const *", "Rec const *const *"),
]


def _header(slots: str) -> str:
    return (
        f"#pragma once\n{_TYPES}namespace ns {{ class K : public Base {{ public:\n"
        f"  typedef int Own;\n{slots}\n  int last; }}; }}\n"
    )


def _build(root: Path, side: str, header: str, source: str) -> Path:
    """``api.h`` and a library that defines its functions as *source* does."""
    work = root / side
    work.mkdir()
    (work / "api.h").write_text(header)
    (work / "lib.cpp").write_text(source)
    subprocess.run(
        ["g++", "-shared", "-fPIC", "-g0", "-w", "-s", "lib.cpp", "-o", "libx.so"]
        + ["-fkeep-inline-functions", "-Wl,-soname,libx.so"],
        cwd=work,
        check=True,
    )
    return work


def _dump(work: Path, backend: str) -> AbiSnapshot:
    driver = "clang++" if backend == "clang" else "g++"
    return run_dump(
        work / "libx.so",
        "elf",
        [work / "api.h"],
        version=work.name,
        lang="c++",
        lang_explicit=True,
        frontend=backend,
        compile=CompileContext(gcc_path=driver, frontend=backend),
        public_headers=[work / "api.h"],
    )


def _need(backend: str) -> None:
    driver = "clang++" if backend == "clang" else backend
    if not shutil.which(driver) or not shutil.which("g++"):
        pytest.skip(f"needs {driver} and g++")


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_a_returned_type_changes_exactly_when_the_compiler_says_so(
    tmp_path: Path, backend: str
) -> None:
    """The return type is not mangled, so nothing but the headers shows it."""
    _need(backend)
    pairs = list(combinations(SPELLINGS, 2))
    aliases = "".join(
        f"  static const bool same{at} = std::is_same<{a}, {b}>::value;\n"
        for at, (a, b) in enumerate(pairs)
    )
    prints = "".join(
        f"std::putchar('0' + ns::K::same{at});" for at in range(len(pairs))
    )
    (tmp_path / "o.cpp").write_text(
        f"#include <cstdio>\n#include <type_traits>\n{_header(aliases)}"
        f"int main() {{ {prints} }}\n"
    )
    subprocess.run(["g++", "-w", "o.cpp", "-o", "o"], cwd=tmp_path, check=True)
    same = subprocess.check_output([tmp_path / "o"], text=True)
    snapshots = []
    for side, name in enumerate(("old", "new")):
        slots = [f"{pair[side]} m{at}_()" for at, pair in enumerate(pairs)]
        header = _header(";\n".join(slots) + ";")
        source = _header("\n".join(f"{s} {{ __builtin_trap(); }}" for s in slots))
        snapshots.append(_dump(_build(tmp_path, name, header, source), backend))
    changed = {
        int(found[1])
        for c in compare(*snapshots).changes
        if (found := re.search(r"\d+m(\d+)_", c.symbol or ""))
    }
    # CastXML prints ``Num`` for ``::Num`` too, which leaves nothing to compare.
    old_names, new_names = (
        {f.name.rpartition("::")[2]: f.return_type for f in s.declarations.functions}
        for s in snapshots
    )
    wrong = [
        pair
        for at, (pair, answer) in enumerate(zip(pairs, same, strict=True))
        if (at in changed) is (answer == "1")
        and (answer == "1" or old_names[f"m{at}_"] != new_names[f"m{at}_"])
    ]
    # Whether ``Item`` is the base's or the global one is not read from the bases.
    assert wrong == ([("short", "Item")] if backend == "clang" else [])


#: What the class declares, the old member and the new member. Each pair is one
#: declaration to the compiler, so an old client and a rebuilt one see no change.
SAME = {
    "parameter": ("typedef int Num;", "int get(int p);", "int get(Num p);"),
    "both": ("typedef int Num;", "int get(int p);", "Num get(Num p);"),
    "back": ("typedef int Num;", "Num get(Num p);", "int get(int p);"),
    "using": ("using Num = int;", "int get(int p) const;", "Num get(Num p) const;"),
    "static": ("typedef int Num;", "static int get(int);", "static Num get(Num);"),
    "virtual": ("typedef int Num;", "virtual int get(int);", "virtual Num get(Num);"),
    "lvalue": ("typedef int Num;", "int get(int) &;", "Num get(Num) &;"),
    "noexcept": ("typedef int Num;", "int get() noexcept;", "Num get() noexcept;"),
    "chain": ("typedef int A; typedef A Num;", "A get(int);", "Num get(Num);"),
    "record": ("", "Rec get(Rec p);", "RecA get(RecA p);"),
    "record scope": ("", "Rec get(Rec p);", "ns::Rec get(ns::Rec p);"),
    "pointer": ("", "Rec *get(const Rec *p);", "RecP get(CRecP p);"),
    "reference": ("", "const Rec &get(Rec &p);", "const RecA &get(RecA &p);"),
    "enum": ("", "Mode get(Mode p);", "ModeA get(ModeA p);"),
    "template": ("", "Box<int> get(Box<int> p);", "BoxI get(Box<Int> p);"),
    "alias template": ("", "Rec *get(Rec *);", "Same<Rec *> get(Same<Rec> *);"),
    "callback": ("", "Cb get(int (*p)(Rec, int));", "Cb get(Cb p);"),
    "array": ("typedef int Row[4];", "int get(int *p);", "int get(Row p);"),
    "overloads": (
        "typedef int Num;",
        "int get(int); int get(double); int get(int) const;",
        "int get(Num); int get(double); Num get(Num) const;",
    ),
    "conversion": ("typedef int Num;", "operator int();", "operator Num();"),
    "constructor": ("typedef int Num;", "K(int p);", "K(Num p);"),
    "constructors": (
        "typedef int Num;",
        "K(int p, Rec q); K(double p); explicit K(long);",
        "K(Num p, RecA q); K(double p); explicit K(ns::Num);",
    ),
    "field": ("typedef int Num;", "int f; Rec *g;", "Num f; RecP g;"),
    "static member": ("typedef int Num;", "static int s;", "static Num s;"),
}


def _classes(side: int, defined: bool) -> str:
    text = ""
    for at, (types, *members) in enumerate(SAME.values()):
        member = members[side].replace("K(", f"K{at}(")
        if defined:
            member = re.sub(r"(?<=\))([^();]*);", r"\1 { __builtin_trap(); }", member)
        text += f"class K{at} {{ public: {types} {member} int last; }};\n"
        if defined and " s;" in member:
            text += f"int K{at}::s;\n"
    end = "{ __builtin_trap(); }" if defined else ";"
    extern = "" if defined else "extern "
    return text + (
        "template <class T> struct Pat { typedef int Num; typedef Rec R;\n"
        f"  {('int size(Rec)', 'Num size(R)')[side]}; Num last; }};\n"
        f"{extern}{('int *', 'Ptr')[side]} item;\n"
        f"{('Rec *', 'RecP')[side]} make({('int', 'Int')[side]}) {end}\n"
    )


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_a_respelled_member_is_no_change(tmp_path: Path, backend: str) -> None:
    """Every kind of slot, each in a class of its own."""
    _need(backend)
    sides = []
    for side, name in enumerate(("old", "new")):
        header, source = (
            _TYPES + f"namespace ns {{ {_classes(side, defined)} }}\n"
            for defined in (False, True)
        )
        _build(tmp_path, name, f"#pragma once\n{header}", source)
        sides.append(_dump(tmp_path / name, backend))
    result = compare(*sides)
    assert [(c.kind.value, c.symbol, c.new_value) for c in result.changes] == []


#: As above, but the compiler sees two types (or lookup finds another one).
DIFFERENT = {
    "other type": ("typedef long Num;", "int get();", "Num get();"),
    "shadowed": ("typedef long Int;", "ns::Int get();", "Int get();"),
    "pointee const": ("", "Rec *get();", "CRecP get();"),
    "argument": ("", "Box<Rec> get();", "Box<in::Rec> get();"),
    "scope": ("", "Rec *get();", "in::Rec *get();"),
    "signedness": ("", "int get();", "UInt get();"),
    "alias template": ("", "Same<int> get();", "Same<long> get();"),
    "field": ("typedef long Num;", "int f;", "Num f;"),
}


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("case", DIFFERENT)
def test_an_alias_does_not_hide_a_new_type(
    tmp_path: Path, backend: str, case: str
) -> None:
    _need(backend)
    if (backend, case) == ("castxml", "shadowed"):
        pytest.skip("CastXML prints both names as Int")
    types, *members = DIFFERENT[case]
    sides = []
    for name, member in zip(("old", "new"), members):
        text = _header(f"{types} {member}")
        text = text.replace("typedef int Own;", "")
        _build(tmp_path, name, text, '#include "api.h"\nint keep() { return 0; }\n')
        sides.append(_dump(tmp_path / name, backend))
    assert compare(*sides).verdict.value not in {"NO_CHANGE", "COMPATIBLE"}


#: The scope a symbol's unqualified names are looked up in, by the mangling.
SCOPES = {
    "_ZN2ns1K3getEv": Scope("ns::K"),
    "_ZNK2ns1K3getEv": Scope("ns::K"),
    "_ZN2ns4freeEv": Scope("ns"),
    "_Z4freev": Scope(""),
    "_ZN2ns3BoxIiE3getEv": Scope("ns::Box<int>", in_template=True),
    "_ZN2ns1K3getIiEET_v": Scope(None, in_template=True),
    "not mangled": Scope(None, in_template=True),
}


@pytest.mark.parametrize("symbol", SCOPES)
def test_the_scope_of_a_symbol(symbol: str) -> None:
    assert scope_of(symbol) == SCOPES[symbol]


@pytest.mark.parametrize(
    ("spelling", "scope", "proven"),
    [
        ("Num", Scope("ns::K"), True),
        ("Num", Scope("ns"), True),
        ("Num", Scope("ns::Box", in_template=True), False),  # a parameter?
        # An instantiation is spelled with its arguments in place.
        ("Num", Scope("ns::Box<int>", in_template=True), True),
        ("ns::Num", Scope(""), True),
        ("::Num", Scope("ns::K"), True),
        ("Num", Scope(None), False),  # two aliases, no scope to choose by
        ("Num T::*", Scope("ns"), False),
        ("decltype(x)", Scope("ns"), False),
        ("Num &&&", Scope("ns"), False),
        ("Num<int>", Scope("ns"), False),
        ("Box<", Scope("ns"), False),
        ("", Scope("ns"), False),
    ],
)
def test_a_name_is_proven_or_left_open(
    spelling: str, scope: Scope, proven: bool
) -> None:
    snapshot = AbiSnapshot(
        library="libx.so",
        version="1",
        typedefs={"Num": "int"},
        typedefs_qualified={"Num": "int", "ns::Num": "long"},
        types=[RecordType(name="K", kind="class", qualified_name="ns::K")],
        language_profile="cpp",
        from_headers=True,
        ast_producer="clang",
        cxx_source_names={},
    )
    names = CxxTypeNames(snapshot)
    assert (names.slots[Slot(spelling, False, scope)] is not None) is proven
