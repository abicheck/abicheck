"""Edits of names, class facts and attributes, judged by building the clients.

Every case is a library in two versions and a client of the old one. The
oracle is measured, not stated: the client built against the old release runs
with the new library, and the same source is built again against the new
release. The checker sees the stripped libraries and their headers, through
the CLI, with both header backends, and its verdict has to match.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import pytest

from tests._abicheck_subprocess import abicheck_command, abicheck_env

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="ELF fixtures"),
    pytest.mark.skipif(
        not (shutil.which("g++") and shutil.which("clang++")),
        reason="needs g++/clang++",
    ),
]


class Side(NamedTuple):
    header: str
    source: str = ""


class Case(NamedTuple):
    old: Side
    new: Side
    #: declarations of the client, then the expression ``main`` prints.
    decls: str
    expr: str
    #: a kind the report has to hold; "" when the edit needs none.
    kind: str = ""
    language: str = "c++"


#: The verdicts each measured outcome allows.
QUIET = {"NO_CHANGE", "COMPATIBLE"}
ALLOWED = {
    "breaks": {"BREAKING"},
    "rejects": {"API_BREAK"},
    "differs": {"COMPATIBLE", "COMPATIBLE_WITH_RISK", "API_BREAK"},
    "accepts": QUIET,
}
#: These promise the caller's optimizer or its warnings something: a client
#: other than the case's own can feel them, so they may read as a risk.
RISKY = {"func_contract_attribute_added", "func_contract_attribute_removed"}
#: The ones only a warning answers to. Without one no client is worse off.
WARNS = ("warn_unused_result", "nodiscard", "format", "sentinel")

_V = "int f(const V &v)"
_BODY = "int f(const V &v) { return v.b * 10 + v.a; }"
_VERSIONED = "namespace n { %snamespace %s { %s } }"


_CONSTRUCTED = "namespace n { struct Q { int q; }; %s %s }; }"
_DISPATCHED = "virtual int g(const S &);"


def _versions(*spaces: tuple[str, str]) -> str:
    """A class with *members* in each namespace; the last namespace is inline."""
    made = (
        f"{'inline ' if (name, members) == spaces[-1] else ''}namespace {name} "
        f"{{ struct S {{ {members} }}; S &make(); }}"
        for name, members in spaces
    )
    return f"namespace n {{ {' '.join(made)} }}"


def _defined(space: str, members: str = _DISPATCHED) -> str:
    parameters = members.partition("(")[2].removesuffix(";")
    return (
        f"int n::{space}::S::g({parameters} {{ return 3; }} "
        f"n::{space}::S &n::{space}::make() {{ static S s; return s; }} "
    )


def _friend(grant: str, extra: str = "") -> Side:
    return Side(
        f"namespace n {{ {extra}class C {{ public: C(); private: {grant}int v; }}; }}",
        "n::C::C() : v(4) {}",
    )


def _reader(name: str) -> str:
    return f"namespace n {{ {name} {{ public: static int get(C &c) {{ return c.v; }} }}; }}"


CASES: dict[str, Case] = {
    # -- friends that let a client's own class in
    "friend_struct_in_a_namespace_withdrawn": Case(
        _friend("friend struct Probe; "),
        _friend(""),
        _reader("struct Probe"),
        "[] { n::C c; return n::Probe::get(c); }()",
        "class_template_friend_removed",
    ),
    "friend_defined_by_the_header_withdrawn": Case(
        _friend("friend class Own; ", "class Own { public: int k = 2; }; "),
        _friend("", "class Own { public: int k = 2; }; "),
        "",
        "n::Own().k",
    ),
    # -- a member initializer the client's code gained
    "member_initializer_of_a_pointer_and_a_double": Case(
        Side("struct V { double a; int b; const char *p; };\n" + _V + ";", _BODY),
        Side(
            'struct V { double a; int b = 3; const char *p = "x"; };\n' + _V + ";",
            _BODY,
        ),
        "",
        "f(V{1.0})",
        "field_default_initializer_changed",
    ),
    # -- volatile
    "field_volatile_behind_a_pointer": Case(
        Side("struct V { int a; int b; };\n" + _V + ";", _BODY),
        Side("struct V { int a; volatile int b; };\n" + _V + ";", _BODY),
        "",
        "[] { V v = {1, 2}; int &r = v.b; r = 5; return f(v); }()",
        "field_became_volatile",
    ),
    # -- nested types no function mentions
    "nested_struct_of_a_struct_dropped": Case(
        Side("namespace n { struct O { struct I { int k; }; int f(); }; }"),
        Side("namespace n { struct O { int f(); }; }"),
        "",
        "n::O::I{3}.k",
        "type_removed",
    ),
    "private_nested_class_dropped": Case(
        Side(
            "class O { class I { int k; }; public: int f(); };",
            "int O::f() { return 2; }",
        ),
        Side("class O { public: int f(); };", "int O::f() { return 2; }"),
        "",
        "O().f()",
    ),
    # -- overload sets a base takes part in
    "using_brings_a_closer_overload": Case(
        Side(
            "struct B { int s(char); }; struct D : B { int s(long); };",
            "int B::s(char) { return 1; } int D::s(long) { return 2; }",
        ),
        Side(
            "struct B { int s(char); }; struct D : B { using B::s; int s(long); };",
            "int B::s(char) { return 1; } int D::s(long) { return 2; }",
        ),
        "",
        "D().s('a')",
        "overload_added",
    ),
    "static_member_redeclared_in_the_derived_class": Case(
        Side(
            "struct B { static int s(int); }; struct D : B {};",
            "int B::s(int v) { return v; }",
        ),
        Side(
            "struct B { static int s(int); }; struct D : B { static int s(int); };",
            "int B::s(int v) { return v; } int D::s(int v) { return v + 9; }",
        ),
        "",
        "D::s(1)",
        "base_member_hidden",
    ),
    "member_redeclared_private_in_the_derived_class": Case(
        Side(
            "struct B { int s(int); }; struct D : B {};",
            "int B::s(int v) { return v; }",
        ),
        Side(
            "struct B { int s(int); }; struct D : B { private: int s(int); };",
            "int B::s(int v) { return v; } int D::s(int v) { return v; }",
        ),
        "",
        "D().s(1)",
        "base_member_hidden",
    ),
    # -- an entity that moved and left its name behind
    "header_enum_moved_with_using": Case(
        Side("namespace a { enum class E { X = 2 }; }"),
        Side("namespace b { enum class E { X = 2 }; } namespace a { using b::E; }"),
        "",
        "int(a::E::X)",
    ),
    "header_struct_moved_with_alias": Case(
        Side("namespace a { struct S { int x; }; }"),
        Side("namespace b { struct S { int x; }; } namespace a { using S = b::S; }"),
        "",
        "a::S{6}.x",
    ),
    "moved_struct_a_function_takes": Case(
        Side(
            "namespace a { struct S { int x; }; } int f(const a::S &);",
            "int f(const a::S &s) { return s.x; }",
        ),
        Side(
            "namespace b { struct S { int x; }; } namespace a { using b::S; } "
            "int f(const a::S &);",
            "int f(const a::S &s) { return s.x; }",
        ),
        "",
        "f(a::S{6})",
    ),
    "moved_struct_whose_layout_changed": Case(
        Side(
            'namespace a { struct S { int x; }; } extern "C" int f(const a::S &);',
            "int f(const a::S &s) { return s.x; }",
        ),
        Side(
            "namespace b { struct S { int pad; int x; }; } "
            'namespace a { using b::S; } extern "C" int f(const a::S &);',
            "int f(const a::S &s) { return s.x * 0 + s.pad + 1; }",
        ),
        "",
        "[] { a::S s; s.x = 6; return f(s); }()",
    ),
    # -- friends that became ordinary functions
    "friend_operator_moved_to_namespace_scope": Case(
        Side(
            "namespace n { struct S { int x; friend bool operator==(S l, S r) "
            "{ return l.x == r.x; } }; }"
        ),
        Side(
            "namespace n { struct S { int x; }; inline bool operator==(S l, S r) "
            "{ return l.x == r.x; } }"
        ),
        "",
        "n::S{1} == n::S{1}",
    ),
    "friend_operator_dropped": Case(
        Side(
            "namespace n { struct S { int x; friend bool operator==(S l, S r) "
            "{ return l.x == r.x; } }; }"
        ),
        Side("namespace n { struct S { int x; }; }"),
        "",
        "n::S{1} == n::S{1}",
        "hidden_friend_removed",
    ),
    # -- inline namespaces
    "one_method_entered_an_inline_namespace": Case(
        Side("namespace n { struct S { int g(); }; }", "int n::S::g() { return 3; }"),
        Side(
            _VERSIONED % ("inline ", "abi_x", "struct S { int g(); };"),
            "int n::S::g() { return 3; }",
        ),
        "",
        "n::S().g()",
        "inline_namespace_moved",
    ),
    "one_function_between_unversioned_inline_namespaces": Case(
        Side(
            _VERSIONED % ("inline ", "stable", "int g();"),
            "int n::stable::g() { return 3; }",
        ),
        Side(
            _VERSIONED % ("inline ", "fresh", "int g();"),
            "int n::fresh::g() { return 3; }",
        ),
        "",
        "n::g()",
        "inline_namespace_moved",
    ),
    "class_in_a_namespace_that_is_no_longer_inline": Case(
        Side(_VERSIONED % ("inline ", "v3", "struct S { int x; };")),
        Side(_VERSIONED % ("", "v3", "struct S { int x; };")),
        "",
        "n::S{5}.x",
        "using_declaration_removed",
    ),
    # CastXML writes a C function without its namespace.
    **{
        f"c_function_moved_to_another_namespace_{name}": Case(
            Side(form % "a", 'extern "C" int f(int v) { return v; }'),
            Side(form % "b", 'extern "C" int f(int v) { return v; }'),
            "",
            "a::f(3)",
            "inline_namespace_version_bumped",
        )
        for name, form in (
            ("declared_alone", 'namespace %s { extern "C" int f(int); }'),
            ("in_a_block_inside", 'namespace %s { extern "C" { int f(int); } }'),
            ("in_a_block_around", 'extern "C" { namespace %s { int f(int); } }'),
        )
    },
    # CastXML gives a constructor no symbol, so its class is read from its key.
    **{
        f"constructor_ties_with_a_longer_one_{name}": Case(
            Side(_CONSTRUCTED % (owner, f"S({took});"), f"{owned}::S({took}) {{}}"),
            Side(
                _CONSTRUCTED % (owner, f"S({took}); S({took}, int = 0);"),
                f"{owned}::S({took}) {{}} {owned}::S({took}, int) {{}}",
            ),
            "",
            f"({owned}(n::Q()), 3)",
            "overload_ambiguity_introduced",
        )
        for name, owner, owned, took in (
            ("by_value", "struct S {", "n::S", "Q"),
            ("by_reference", "struct S {", "n::S", "const Q &"),
            (
                "in_a_class",
                "struct O { struct S; }; struct O::S {",
                "n::O::S",
                "const Q &",
            ),
        )
    },
    # A virtual function of ``v2`` has another symbol than that of ``v1``.
    **{
        f"new_version_of_a_virtual_class_{name}": Case(
            Side(_versions(("v1", _DISPATCHED)), _defined("v1")),
            Side(
                _versions(("v1", _DISPATCHED), ("v2", members)),
                _defined("v1") + _defined("v2", members),
            ),
            "",
            "n::make().g(n::make())",
            kind,
        )
        for name, members, kind in (
            ("declared_alike", _DISPATCHED, "func_added"),
            (
                "with_an_argument_more",
                "virtual int g(const S &, int);",
                "using_declaration_removed",
            ),
        )
    },
    "new_version_beside_two_old_ones": Case(
        Side(
            "namespace n { namespace v1 { int g(); } inline namespace v2 { int g(); } }",
            "int n::v1::g() { return 3; } int n::v2::g() { return 3; }",
        ),
        Side(
            "namespace n { namespace v1 { int g(); } namespace v2 { int g(); } "
            "inline namespace v3 { int g(); } }",
            "int n::v1::g() { return 3; } int n::v2::g() { return 3; } "
            "int n::v3::g() { return 3; }",
        ),
        "",
        "n::g() + n::v1::g()",
        "func_added",
    ),
    # -- attributes of C functions
    **{
        f"c_attribute_{name}_{verb}": Case(
            Side(before + declared, body),
            Side(after + declared, body),
            "",
            call,
            f"func_contract_attribute_{verb}",
            "c",
        )
        for name, text, declared, body, call in (
            (
                "format",
                "__attribute__((format(printf, 1, 2))) ",
                "int out(const char *f, ...);",
                "int out(const char *f, ...) { return f[0] == '%'; }",
                'out("%d", 1)',
            ),
            (
                "const",
                "__attribute__((const)) ",
                "int twice(int);",
                "int twice(int v) { return 2 * v; }",
                "twice(2)",
            ),
            (
                "pure_macro",
                "#include <sys/cdefs.h>\n__attribute_pure__ ",
                "int half(int);",
                "int half(int v) { return v / 2; }",
                "half(4)",
            ),
            (
                "unused_result",
                "__attribute__((warn_unused_result)) ",
                "int take(int);",
                "int take(int v) { return v; }",
                "(take(3), 1)",
            ),
            (
                "sentinel",
                "__attribute__((sentinel)) ",
                "int all(const char *f, ...);",
                "int all(const char *f, ...) { return f[0]; }",
                'all("a", (char *)0)',
            ),
        )
        for verb, before, after in (("added", "", text), ("removed", text, ""))
    },
}


def _compiler(case: Case) -> list[str]:
    return ["gcc", "-std=gnu11"] if case.language == "c" else ["g++", "-std=c++17"]


def _build(directory: Path, case: Case, side: Side) -> None:
    directory.mkdir()
    (directory / "api.h").write_text(
        f"#pragma once\n{side.header}\nint anchor(void);\n"
    )
    suffix = "c" if case.language == "c" else "cpp"
    source = directory / f"lib.{suffix}"
    source.write_text(
        f'#include "api.h"\n{side.source}\nint anchor(void) {{ return 1; }}\n'
    )
    subprocess.run(
        [*_compiler(case), "-shared", "-fPIC", "-s", str(source)]
        + ["-o", str(directory / "liba.so")],
        check=True,
        capture_output=True,
    )


def _client(root: Path, case: Case, side: str) -> Path | None:
    source = root / ("client.c" if case.language == "c" else "client.cpp")
    source.write_text(
        '#include <stdio.h>\n#include "api.h"\n'
        f'{case.decls}\nint main(void) {{ printf("%d", (int)({case.expr})); return 0; }}\n'
    )
    binary = root / f"client_{side}"
    done = subprocess.run(
        [*_compiler(case), f"-I{root / side}", str(source), f"-L{root / side}"]
        + ["-la", "-o", str(binary)],
        check=False,
        capture_output=True,
    )
    return binary if done.returncode == 0 else None


def _run(binary: Path, library: Path) -> str | None:
    done = subprocess.run(
        [str(binary)],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "LD_LIBRARY_PATH": str(library), "LD_BIND_NOW": "1"},
    )
    return done.stdout if done.returncode == 0 else None


def _outcome(root: Path, case: Case) -> str:
    """What the edit does to the case's client, measured."""
    built = _client(root, case, "old")
    assert built is not None
    before = _run(built, root / "old")
    assert before is not None
    if _run(built, root / "new") != before:
        return "breaks"
    again = _client(root, case, "new")
    if again is None:
        return "rejects"
    return "accepts" if _run(again, root / "new") == before else "differs"


def read(tmp_path: Path, case: Case) -> tuple[str, dict[str, tuple[str, set[str]]]]:
    """The measured outcome, and what each header backend answers: the verdict
    and the kinds."""
    _build(tmp_path / "old", case, case.old)
    _build(tmp_path / "new", case, case.new)
    answers = {}
    for backend in ("castxml", "clang"):
        done = subprocess.run(
            abicheck_command("compare")
            + [str(tmp_path / side / "liba.so") for side in ("old", "new")]
            + [f"-H{side}={tmp_path / side / 'api.h'}" for side in ("old", "new")]
            + ["-o", "json=-"],
            capture_output=True,
            text=True,
            env={**abicheck_env(), "ABICHECK_AST_FRONTEND": backend},
            check=False,
        )
        assert done.stdout.startswith("{"), done.stderr
        report = json.loads(done.stdout)
        kinds = {change["kind"] for change in report["changes"]}
        answers[backend] = report["verdict"], kinds
    return _outcome(tmp_path, case), answers


def misjudged(tmp_path: Path, case: Case) -> list[str]:
    """Measures *case*; each header backend that answers outside the outcome."""
    outcome, answers = read(tmp_path, case)
    allowed = set(ALLOWED[outcome])
    warning = case.kind.endswith("attribute_removed") and any(
        word in case.old.header for word in WARNS
    )
    if case.kind in RISKY and not warning:
        allowed.add("COMPATIBLE_WITH_RISK")
    return [
        f"{backend}: {outcome}, {verdict} {sorted(kinds)}"
        for backend, (verdict, kinds) in answers.items()
        if verdict not in allowed or (case.kind and case.kind not in kinds)
    ]


@pytest.mark.parametrize("name", CASES)
def test_the_verdict_matches_the_measured_client(tmp_path: Path, name: str) -> None:
    assert misjudged(tmp_path, CASES[name]) == []
