# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""Class-layout and calling-convention edits, judged against a real client.

Bug class: an edit to a base list, a vtable, a special member or an alias was
judged by its spelling instead of by what it did to the compiled object, in one
evidence lane or in all of them. Each case is an edit with a client; the oracle
is that client, built against the old library and run with the new one. A case
whose client misbehaves must be BREAKING in every lane that has the evidence,
and one whose client is unaffected must not be, so the harmless and the harmful
sibling of each rule stand next to each other.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds and runs ELF"),
    pytest.mark.skipif(shutil.which("g++") is None, reason="g++ unavailable"),
    pytest.mark.skipif(shutil.which("castxml") is None, reason="castxml unavailable"),
    pytest.mark.skipif(shutil.which("clang++") is None, reason="clang++ unavailable"),
]

LANES = ("castxml", "clang", "dwarf")


@dataclass(frozen=True)
class Edit:
    old: str
    new: str
    impl: str
    main: str
    breaks: bool
    #: Added to the new library's source.
    impl_new: str = ""
    #: Lanes that cannot see the edit, with the reason in a comment beside it.
    blind: frozenset[str] = frozenset()
    lang: str = "c++"


_IFACE = "struct I{virtual ~I();%svirtual %s ids()const=0;}; int use(const I&);"
_TWO = (
    "struct P{virtual ~P(){}virtual int p(){return 1;}};"
    "struct S{virtual ~S(){}virtual int s(){return 2;}};"
)
_VALUE_MAIN = 'D d;d.b=5;printf("%d",use(d));'
_FINAL = (
    "class A%s{public:static A*mk();virtual ~A();virtual int f();%sprotected:A();};"
    "int call(A*);"
)
#: Nor may a client copy it: an implicit copy constructor is client code that
#: names the vtable.
_SEALED = _FINAL.replace("protected:A();", "private:A();A(const A&);") % (
    " final",
    "%s",
)

EDITS: dict[str, Edit] = {
    "empty_base_added": Edit(
        "struct Tag{}; struct A{int x;}; int get(A*);",
        "struct Tag{}; struct A:Tag{int x;}; int get(A*);",
        "int get(A*a){return a->x;}",
        'A a;a.x=5;printf("%d",get(&a));',
        breaks=False,
    ),
    "template_base_added": Edit(
        "template<class T>struct Eq{}; struct A{int x;}; int get(A*);",
        "template<class T>struct Eq{}; struct A:Eq<A>{int x;}; int get(A*);",
        "int get(A*a){return a->x;}",
        'A a;a.x=5;printf("%d",get(&a));',
        breaks=False,
    ),
    "template_base_with_a_field_added": Edit(
        "template<class T>struct Eq{int b;}; struct A{int x;}; int get(A*);",
        "template<class T>struct Eq{int b;}; struct A:Eq<A>{int x;}; int get(A*);",
        "int get(A*a){return a->x;}",
        'A a[2];a[0].x=5;a[1].x=6;printf("%d",get(a));',
        breaks=True,
    ),
    # Two subobjects of one empty type may not share an address.
    "empty_base_added_beside_a_first_member_of_its_type": Edit(
        "struct Tag{}; struct A{Tag t;int x;}; long at(A*);",
        "struct Tag{}; struct A:Tag{Tag t;int x;}; long at(A*);",
        "long at(A*a){return (char*)&a->t-(char*)a;}",
        'A a;printf("%ld",at(&a));',
        breaks=True,
    ),
    "base_with_a_field_added": Edit(
        "struct B{int b;}; struct A{int x;}; int get(A*);",
        "struct B{int b;}; struct A:B{int x;}; int get(A*);",
        "int get(A*a){return a->x;}",
        'A a[2];a[0].x=5;a[1].x=6;printf("%d",get(a));',
        breaks=True,
    ),
    "base_split_in_two_without_moving_a_member": Edit(
        "struct B{int a;int b;}; struct A:B{int x;}; int get(A*);",
        "struct C{int a;}; struct B:C{int b;}; struct A:B{int x;}; int get(A*);",
        "int get(A*a){return a->a*100+a->b*10+a->x;}",
        'A a;a.a=1;a.b=2;a.x=3;printf("%d",get(&a));',
        breaks=False,
    ),
    "polymorphic_bases_swapped": Edit(
        _TWO + "struct M:P,S{M();}; S*as(M*); int call(S*);",
        _TWO + "struct M:S,P{M();}; S*as(M*); int call(S*);",
        "M::M(){} S*as(M*m){return m;} int call(S*s){return s->s();}",
        'M m;printf("%d",as(&m)==static_cast<S*>(&m));',
        breaks=True,
    ),
    # Itanium 2.5.2: an override of a non-primary base's virtual gets a slot of
    # its own in the primary table, ahead of the virtuals declared after it.
    # GCC describes a class whose vtable it does not emit by a declaration.
    "secondary_base_override_added": Edit(
        _TWO + "struct M:P,S{virtual int t()=0;}; int use(M*);",
        _TWO
        + "struct M:P,S{int s()override{return 3;}virtual int t()=0;}; int use(M*);",
        "int use(M*m){return m->t();}",
        'struct D:M{int t()override{return 7;}};D d;printf("%d",use(&d));',
        breaks=True,
        blind=frozenset({"dwarf"}),
    ),
    "secondary_base_override_removed": Edit(
        _TWO
        + "struct M:P,S{int s()override{return 3;}virtual int t()=0;}; int use(M*);",
        _TWO + "struct M:P,S{virtual int t()=0;}; int use(M*);",
        "int use(M*m){return m->t();}",
        'struct D:M{int t()override{return 7;}};D d;printf("%d",use(&d));',
        breaks=True,
        blind=frozenset({"dwarf"}),
    ),
    "primary_base_override_added": Edit(
        _TWO + "struct M:P,S{virtual int t()=0;}; int use(M*);",
        _TWO
        + "struct M:P,S{int p()override{return 3;}virtual int t()=0;}; int use(M*);",
        "int use(M*m){return m->t();}",
        'struct D:M{int t()override{return 7;}};D d;printf("%d",use(&d));',
        breaks=False,
    ),
    # A nearly empty virtual base is a primary base too (Itanium 2.4).
    "nearly_empty_virtual_base_override_added": Edit(
        _TWO + "struct M:virtual P{virtual int t()=0;}; int use(M*);",
        _TWO
        + "struct M:virtual P{int p()override{return 3;}virtual int t()=0;}; int use(M*);",
        "int use(M*m){return m->t();}",
        'struct D:M{int t()override{return 7;}};D d;printf("%d",use(&d));',
        breaks=False,
    ),
    "base_gains_a_destructor_of_a_value_parameter": Edit(
        "struct B{int b;}; struct D:B{}; int use(D);",
        "struct B{int b;~B();}; struct D:B{}; int use(D);",
        "int use(D d){return d.b;}",
        _VALUE_MAIN,
        breaks=True,
        impl_new="B::~B(){}",
    ),
    "trivial_base_added_to_a_value_parameter": Edit(
        "struct E{}; struct D{int b;}; int use(D);",
        "struct E{}; struct D:E{int b;}; int use(D);",
        "int use(D d){return d.b;}",
        _VALUE_MAIN,
        breaks=False,
    ),
    # With every copy and move constructor deleted a class goes by address.
    "noncopyable_base_added_to_a_value_parameter": Edit(
        "struct N{N()=default;N(const N&)=delete;}; struct D{int b;}; int use(D);",
        "struct N{N()=default;N(const N&)=delete;}; struct D:N{int b;}; int use(D);",
        "int use(D d){return d.b;}",
        'printf("%d",use(D()));',
        breaks=True,
    ),
    "move_only_base_added_to_a_value_parameter": Edit(
        "struct N{N()=default;N(N&&)=default;}; struct D{int b;}; int use(D);",
        "struct N{N()=default;N(N&&)=default;}; struct D:N{int b;}; int use(D);",
        "int use(D d){return d.b;}",
        'printf("%d",use(D())*0);',
        breaks=False,
    ),
    "copy_constructor_added_to_a_type_used_by_pointer": Edit(
        "struct D{int b;}; int use(D*);",
        "struct D{int b;D()=default;D(const D&);}; int use(D*);",
        "int use(D*d){return d->b;}",
        'D d;d.b=5;printf("%d",use(&d));',
        breaks=False,
        impl_new="D::D(const D&o):b(o.b){}",
    ),
    "copy_constructor_added_to_a_type_used_by_value": Edit(
        "struct D{int b;}; int use(D);",
        "struct D{int b;D()=default;D(const D&);}; int use(D);",
        "int use(D d){return d.b;}",
        _VALUE_MAIN,
        breaks=True,
        impl_new="D::D(const D&o):b(o.b){}",
    ),
    "copy_assignment_added_to_a_type_used_by_value": Edit(
        "struct D{int b;}; int use(D);",
        "struct D{int b;D&operator=(const D&);}; int use(D);",
        "int use(D d){return d.b;}",
        _VALUE_MAIN,
        breaks=False,
        impl_new="D&D::operator=(const D&o){b=o.b;return *this;}",
    ),
    "pure_virtual_return_type": Edit(
        _IFACE % ("", "int"),
        _IFACE % ("", "double"),
        "I::~I(){} int use(const I&i){return (int)i.ids();}",
        "struct C:I{decltype(((I*)0)->ids())ids()const override{return 5;}};"
        'C c;printf("%d",use(c));',
        breaks=True,
    ),
    "pure_virtual_unchanged": Edit(
        _IFACE % ("", "int"),
        _IFACE % ("", "signed int"),
        "I::~I(){} int use(const I&i){return (int)i.ids();}",
        'struct C:I{int ids()const override{return 5;}};C c;printf("%d",use(c));',
        breaks=False,
    ),
    "record_reached_through_a_pure_virtual": Edit(
        "struct R{int a;int b;}; struct I{virtual ~I();virtual R*r()=0;};int use(I&);",
        "struct R{int b;int a;}; struct I{virtual ~I();virtual R*r()=0;};int use(I&);",
        "I::~I(){} int use(I&i){return i.r()->a;}",
        'struct C:I{R x;R*r()override{x.a=1;x.b=2;return&x;}};C c;printf("%d",use(c));',
        breaks=True,
    ),
    "virtual_appended_to_a_final_class": Edit(
        _SEALED % "",
        _SEALED % "virtual int g();",
        "A::A(){}A::~A(){}A*A::mk(){return new A;}int A::f(){return 1;}"
        "int call(A*a){return a->f();}",
        'A*a=A::mk();printf("%d",call(a)+a->f());delete a;',
        breaks=False,
        impl_new="int A::g(){return 2;}",
        # DWARF does not say that a class is final: the finding stays breaking.
        blind=frozenset({"dwarf"}),
    ),
    "virtual_inserted_into_a_final_class": Edit(
        "class A final{public:static A*mk();virtual int e();virtual int f();"
        "private:A();};",
        "class A final{public:static A*mk();virtual int e();virtual int g();"
        "virtual int f();private:A();};",
        "A::A(){}A*A::mk(){return new A;}int A::e(){return 0;}int A::f(){return 1;}",
        'A*volatile a=A::mk();int(A::*volatile m)()=&A::f;printf("%d",(a->*m)());',
        breaks=True,
        impl_new="int A::g(){return 2;}",
    ),
    "virtual_appended_to_an_open_class": Edit(
        _FINAL % ("", ""),
        _FINAL % ("", "virtual int g();"),
        "A::A(){}A::~A(){}A*A::mk(){return new A;}int A::f(){return 1;}\n"
        "#ifndef NEW\nint call(A*a){return a->f();}\n#endif",
        'struct D:A{virtual int own(){return 9;}};D d;printf("%d",call(&d));',
        breaks=True,
        impl_new="int A::g(){return 1;}int call(A*a){return a->g();}",
    ),
    "namespaced_alias_retargeted": Edit(
        "namespace n{typedef int T;} n::T get(int);",
        "namespace n{typedef double T;} n::T get(int);",
        "n::T get(int i){return (n::T)i;}",
        'printf("%d",(int)get(5));',
        breaks=True,
    ),
    # GCC describes the attributed union without its members.
    "union_made_transparent": Edit(
        "typedef union{int*i;void*v;}arg; int use(arg);",
        "typedef union{int*i;void*v;}arg __attribute__((transparent_union));"
        "int use(arg);",
        "int use(arg a){return a.i!=0;}",
        'arg a={0};printf("%d",use(a));',
        breaks=False,
        lang="c",
    ),
    "union_member_retyped": Edit(
        "typedef union{int i;int v[2];}arg; int use(arg*);",
        "typedef union{double i;int v[2];}arg; int use(arg*);",
        "int use(arg*a){return (int)a->i;}",
        'arg a;a.i=5;printf("%d",use(&a));',
        breaks=True,
        lang="c",
    ),
}


def _build(tmp: Path, edit: Edit) -> None:
    cxx, ext = ("gcc", "c") if edit.lang == "c" else ("g++", "cpp")
    std = "-std=c11" if edit.lang == "c" else "-std=c++17"
    for side, header in (("old", edit.old), ("new", edit.new)):
        where = tmp / side
        where.mkdir()
        (where / "lib.h").write_text(header + "\n")
        source = '#include "lib.h"\n' + edit.impl + "\n"
        flags = []
        if side == "new":
            source += edit.impl_new + "\n"
            flags = ["-DNEW"]
        (where / f"lib.{ext}").write_text(source)
        command = [cxx, std, "-g", "-Og", "-fPIC", "-shared", *flags]
        command += [f"lib.{ext}", "-o", "liblib.so"]
        subprocess.run(command, cwd=where, check=True, capture_output=True)
        stripped = ["strip", "-g", "liblib.so", "-o", "stripped.so"]
        subprocess.run(stripped, cwd=where, check=True)
    client = tmp / f"client.{ext}"
    client.write_text(
        '#include "lib.h"\n#include <stdio.h>\nint main(void){'
        + edit.main
        + "return 0;}\n"
    )
    command = [cxx, std, "-O0", "-w", "-I", "old", client.name]
    command += ["old/liblib.so", "-o", "client"]
    subprocess.run(command, cwd=tmp, check=True, capture_output=True)


def _client_notices(tmp: Path) -> bool:
    """Whether the old client behaves differently with the new library."""
    runs = []
    for side in ("old", "new"):
        # The client names old/liblib.so; run it where that path is *side*'s.
        where = tmp / f"run_{side}"
        (where / "old").mkdir(parents=True)
        shutil.copy(tmp / side / "liblib.so", where / "old" / "liblib.so")
        run = subprocess.run(
            [str(tmp / "client")], cwd=where, capture_output=True, timeout=20
        )
        runs.append((run.returncode, run.stdout))
    assert runs[0][0] == 0, "the client must work with the library it was built for"
    return runs[0] != runs[1]


def _verdict(tmp: Path, lane: str, lang: str) -> str:
    """The verdict ``abicheck compare`` reports in one evidence lane."""
    library = "liblib.so" if lane == "dwarf" else "stripped.so"
    out = tmp / f"{lane}.json"
    command = ["compare", *(str(tmp / side / library) for side in ("old", "new"))]
    if lane != "dwarf":
        for side in ("old", "new"):
            command += ["--header", f"{side}={tmp / side / 'lib.h'}"]
        std = "c11" if lang == "c" else "c++17"
        settings = (f"frontend={lane}", f"std={std}", f"lang={lang}")
        for setting in settings:
            command += ["--set", f"compile.{setting}"]
    result = CliRunner().invoke(main, [*command, "-o", f"json={out}"])
    assert out.exists(), result.output
    return str(json.loads(out.read_text(encoding="utf-8"))["verdict"])


def _wrong_lanes(tmp: Path, name: str) -> tuple[set[str], dict[str, str]]:
    edit = EDITS[name]
    _build(tmp, edit)
    assert _client_notices(tmp) is edit.breaks, "the case does not show its claim"
    verdicts = {lane: _verdict(tmp, lane, edit.lang) for lane in LANES}
    wrong = {
        lane for lane in LANES if (verdicts[lane] == "BREAKING") is not edit.breaks
    }
    return wrong, verdicts


@pytest.mark.parametrize("name", [n for n in EDITS if not EDITS[n].blind])
def test_every_lane_agrees_with_the_old_client(tmp_path: Path, name: str) -> None:
    wrong, verdicts = _wrong_lanes(tmp_path, name)
    assert not wrong, verdicts


@pytest.mark.known_gap_canary
@pytest.mark.parametrize("name", [n for n in EDITS if EDITS[n].blind])
def test_a_lane_without_the_evidence_differs(tmp_path: Path, name: str) -> None:
    """The lanes that have the evidence agree with the client; only these do not."""
    wrong, verdicts = _wrong_lanes(tmp_path, name)
    assert wrong == EDITS[name].blind, verdicts
