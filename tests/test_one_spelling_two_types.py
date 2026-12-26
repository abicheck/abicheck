# SPDX-License-Identifier: Apache-2.0
"""A result, parameter, field or variable whose spelling hides its type.

``T`` in one scope is not ``T`` in another, a nearer declaration can take a name
over, and CastXML prints every name without its scope. The oracle is a client:
it is built against the old header and run with both libraries. Where its answer
changes, both header backends must report a break. Each pattern also has a twin
that means the same type, which must not become a break.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import pytest

from abicheck.checker import compare
from abicheck.checker_policy import Verdict
from abicheck.compile_context import CompileContext
from abicheck.workflows.dump.native import run_dump

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="ELF libraries"),
]

_TWO = "namespace p { typedef int T; } namespace q { typedef double T; }\n"
_SAME = "namespace p { typedef int T; } namespace q { typedef int T; }\n"
_CLASSES = (
    "namespace p { struct T { int v; }; } "
    "namespace q { struct T { double w; int v; }; }\n"
)
_TRAIT = "template <class X> struct Tr { typedef X T; };\n"


class Pair(NamedTuple):
    """Two headers, the library's definitions and the client's expression."""

    old: str
    new: str
    source_old: str
    source_new: str
    call: str


def _result(prelude: str, old: str, new: str, prelude_new: str | None = None) -> Pair:
    body = "struct K {{ {type} get(int v); }};"
    return Pair(
        prelude + body.format(type=old),
        (prelude_new or prelude) + body.format(type=new),
        f"{old} K::get(int v) {{ return v; }}",
        f"{new} K::get(int v) {{ return v; }}",
        "(double)K().get(3)",
    )


def _c_param(prelude: str) -> Pair:
    declared = 'extern "C" int f({ns}::T v, int w);'
    body = "int f({ns}::T v, int w) {{ return (int)v * 10 + w; }}"
    return Pair(
        prelude + declared.format(ns="p"),
        prelude + declared.format(ns="q"),
        body.format(ns="p"),
        body.format(ns="q"),
        "f(3, 4)",
    )


def _field(prelude: str) -> Pair:
    record = "struct S {{ {ns}::T a; int b; }}; int f(S *);"
    body = "int f(S *s) { return (int)s->a * 10; }"
    return Pair(
        prelude + record.format(ns="p"),
        prelude + record.format(ns="q"),
        body,
        body,
        "([] { S s = {3, 4}; return f(&s); }())",
    )


def _variable(prelude: str) -> Pair:
    return Pair(
        f"{prelude}extern p::T v;",
        f"{prelude}extern q::T v;",
        "p::T v = 3;",
        "q::T v = 3;",
        "(double)v",
    )


def _covariant(base: str) -> Pair:
    """A pointer to a class, narrowed to a class derived from *base*."""
    classes = (
        "namespace p { struct B { int v; }; } namespace q { struct B { int w, v; }; }\n"
        f"struct D : {base} {{ int d; }};\n"
    )
    return Pair(
        classes + "struct K { p::B *mk(); };",
        classes + "struct K { D *mk(); };",
        "p::B *K::mk() { static p::B b; b.v = 7; return &b; }",
        "D *K::mk() { static D d; d.v = 7; return &d; }",
        "K().mk()->v",
    )


def _address(other: str) -> Pair:
    """A reference to ``p::T`` that becomes a pointer to *other*."""
    return Pair(
        _CLASSES + "struct K { p::T &at(); };",
        f"{_CLASSES}struct K {{ {other} *at(); }};",
        "p::T &K::at() { static p::T t; t.v = 5; return t; }",
        f"{other} *K::at() {{ static {other} t; t.v = 5; return &t; }}",
        "K().at().v",
    )


PAIRS = {
    "result in two namespaces": _result(_TWO, "p::T", "q::T"),
    "same alias in two namespaces": _result(_SAME, "p::T", "q::T"),
    "result in two classes": _result(
        "struct P { typedef int T; }; struct Q { typedef double T; };\n",
        "P::T",
        "Q::T",
    ),
    "member of a trait": _result(_TRAIT, "Tr<int>::T", "Tr<double>::T"),
    "alias inside a class template": _result(
        "template <class X> struct Tr { typedef int T; };\n",
        "Tr<int>::T",
        "Tr<int>::T",
        "template <class X> struct Tr { typedef double T; };\n",
    ),
    "specialization of a trait": _result(
        _TRAIT,
        "Tr<int>::T",
        "Tr<int>::T",
        f"{_TRAIT}template <> struct Tr<int> {{ typedef double T; }};\n",
    ),
    "standard container member": _result(
        "#include <vector>\n",
        "std::vector<int>::value_type",
        "std::vector<double>::value_type",
    ),
    "nearer alias": Pair(
        "typedef int T; struct K { T get(int v); };",
        "typedef int T; struct K { typedef double T; T get(int v); };",
        "T K::get(int v) { return v; }",
        "K::T K::get(int v) { return v; }",
        "(double)K().get(3)",
    ),
    "C parameter": _c_param(_TWO),
    "same C parameter": _c_param(_SAME),
    "field": _field(_TWO),
    "same field": _field(_SAME),
    "field of the same size": _field(_TWO.replace("double", "float")),
    "variable": _variable(_TWO.replace("double", "float")),
    "same variable": _variable(_SAME),
    "derived from another class of the name": _covariant("q::B"),
    "derived from the class": _covariant("p::B"),
    "address of another class of the name": _address("q::T"),
    "address of the class": _address("p::T"),
}


def _enum(new: str) -> Pair:
    """One enum whose own edit changes the integer type behind it."""
    held = (
        " struct S { E e; }; struct K { S s; E get(E v); S at(S v); }; extern E last;"
    )
    source = "E K::get(E v) { return v; } S K::at(S v) { return v; } E last = (E)1;"
    return Pair(
        f"enum E {{ A, B }};{held}",
        f"{new}{held}",
        source,
        source,
        "(int)K().get((E)1) + (int)last + (int)K().at(S()).e",
    )


PAIRS |= {
    "same enum, scoped": _enum("enum class E { A, B };"),
    "same enum, fixed to int": _enum("enum E : int { A, B };"),
    "same enum, with a negative member": _enum("enum E { A, B, C = -1 };"),
}

#: The type may now hold a negative value, which an old client reads as a large
#: one. The client below sees the enumerators only, and those agree.
_OTHER_SIGN = {"same enum, fixed to int"}


def _run(root: Path, pair: Pair) -> tuple[str, str]:
    """The old client's answer with the old and the new library."""
    for side, header, source in (
        ("old", pair.old, pair.source_old),
        ("new", pair.new, pair.source_new),
    ):
        (root / side).mkdir()
        (root / side / "api.h").write_text(f"#pragma once\n{header}\n")
        subprocess.run(
            ["g++", "-w", "-shared", "-fPIC", f"-I{root / side}", "-xc++", "-"]
            + ["-o", root / side / "libx.so", "-Wl,-soname,libx.so"],
            input=f'#include "api.h"\n{source}\n',
            text=True,
            check=True,
        )
    subprocess.run(
        ["g++", "-w", "-O0", f"-I{root / 'old'}", "-xc++", "-"]
        + [f"-L{root / 'old'}", "-lx", "-o", root / "client"],
        input='#include "api.h"\n#include <stdio.h>\n'
        f'int main() {{ printf("%g\\n", (double)({pair.call})); }}\n',
        text=True,
        check=True,
    )
    answers = [
        subprocess.run(
            [root / "client"],
            env={"LD_LIBRARY_PATH": str(root / side)},
            capture_output=True,
            text=True,
        )
        for side in ("old", "new")
    ]
    assert answers[0].returncode == 0
    return answers[0].stdout, answers[1].stdout


def _verdicts(tmp_path: Path) -> dict[str, Verdict]:
    """The verdict of each header backend that is installed."""
    verdicts: dict[str, Verdict] = {}
    for backend, driver in (("castxml", "g++"), ("clang", "clang++")):
        if shutil.which(driver) is None or shutil.which(backend) is None:
            continue
        old, new = (
            run_dump(
                tmp_path / side / "libx.so",
                "elf",
                [tmp_path / side / "api.h"],
                version=side,
                lang="c++",
                lang_explicit=True,
                frontend=backend,
                compile=CompileContext(gcc_path=driver, frontend=backend),
                public_headers=[tmp_path / side / "api.h"],
            )
            for side in ("old", "new")
        )
        verdicts[backend] = compare(old, new).verdict
    return verdicts


@pytest.mark.parametrize("name", PAIRS)
def test_a_break_that_the_spelling_hides(name: str, tmp_path: Path) -> None:
    before, after = _run(tmp_path, PAIRS[name])
    breaks = before != after
    # A result in a register that nobody wrote can hold the old value by chance.
    assert breaks or name.startswith(("same", "derived from the", "address of the"))
    verdicts = _verdicts(tmp_path)
    if not verdicts:
        pytest.skip("needs a header backend and its compiler")
    if breaks or name in _OTHER_SIGN:
        assert set(verdicts.values()) == {Verdict.BREAKING}, verdicts
    else:
        assert Verdict.BREAKING not in verdicts.values(), verdicts


#: Shapes that clang prints without the type the name resolves to.
_HIDDEN = {
    "result through a using-declaration": _result(
        f"{_TWO}using p::T;\n", "T", "T", f"{_TWO}using q::T;\n"
    ),
    "result through a using-directive": _result(
        f"{_TWO}using namespace p;\n", "T", "T", f"{_TWO}using namespace q;\n"
    ),
    "result through a namespace alias": _result(
        f"{_TWO}namespace n = p;\n", "n::T", "n::T", f"{_TWO}namespace n = q;\n"
    ),
}


@pytest.mark.parametrize("name", _HIDDEN)
def test_a_type_that_one_backend_does_not_print(name: str, tmp_path: Path) -> None:
    before, after = _run(tmp_path, _HIDDEN[name])
    assert before != after
    verdicts = _verdicts(tmp_path)
    if not verdicts:
        pytest.skip("needs a header backend and its compiler")
    assert set(verdicts.values()) == {Verdict.BREAKING}, verdicts


_POINTER = Pair(
    _TWO + "struct K { p::T *at(); };",
    _TWO + "struct K { q::T *at(); };",
    "p::T *K::at() { static p::T t = 5; return &t; }",
    "q::T *K::at() { static q::T t = 5; return &t; }",
    "*K().at()",
)


def test_a_pointer_to_an_alias_that_castxml_prints_without_its_scope(
    tmp_path: Path,
) -> None:
    before, after = _run(tmp_path, _POINTER)
    assert before != after
    verdicts = _verdicts(tmp_path)
    if "castxml" not in verdicts:
        pytest.skip("needs castxml and its compiler")
    assert set(verdicts.values()) == {Verdict.BREAKING}
