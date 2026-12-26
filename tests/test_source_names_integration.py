"""Names only a caller's source can spell, judged against the compiler.

Every case carries a client. The oracle is the compiler: a break is a client
that compiles against the old header and not against the new one, a control is
one that compiles against both. The checker is asked about the stripped
library plus headers, through the CLI, with both header backends.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, NamedTuple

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


class Case(NamedTuple):
    old: str
    new: str
    client: str
    #: the kind that must report the break; ``None`` for a control.
    kind: str | None


_P = "struct P { int g(int); };\n"
_BOX = "template <class T> struct Box { %s T value; };\n"

CASES = {
    # The condition's ``&&`` and ``const`` are not the function's.
    "template_noexcept_condition": Case(
        "template <class T> T take(T &value) noexcept { return value; }",
        "template <class T> T take(T &value)\n"
        "noexcept(noexcept(static_cast<const T &&>(value))) { return value; }",
        "int c(int &v) { static_assert(noexcept(take(v))); return take(v); }",
        None,
    ),
    # ``Box<float>`` and ``Box<float, 1>`` are one type.
    "default_argument_written_in_a_result": Case(
        "template <class T, int N = 1> struct Box { T v[N]; };\nBox<float> get(int k);",
        "template <class T, int N = 1> struct Box { T v[N]; };\nBox<float, 1> get(int k);",
        "float c() { Box<float> b = get(1); return b.v[0]; }",
        None,
    ),
    # -- using-declarations
    "using_unhides_overload": Case(
        _P + "struct D : P { using P::g; int g(const char *); };",
        _P + "struct D : P { int g(const char *); };",
        "int c(D &d) { return d.g(7); }",
        "using_declaration_removed",
    ),
    "using_reexports_private_base": Case(
        _P + "struct D : private P { using P::g; };",
        _P + "struct D : private P {};",
        "int c(D &d) { return d.g(7); }",
        "using_declaration_removed",
    ),
    "using_publishes_protected_member": Case(
        "struct P { protected: int g(int); };\nstruct D : P { using P::g; };",
        "struct P { protected: int g(int); };\nstruct D : P {};",
        "int c(D &d) { return d.g(7); }",
        "using_declaration_removed",
    ),
    "using_member_type": Case(
        "struct P { typedef int T; };\nstruct D : private P { using P::T; };",
        "struct P { typedef int T; };\nstruct D : private P {};",
        "D::T c;",
        "using_declaration_removed",
    ),
    "inheriting_constructor": Case(
        "namespace n { struct P { P(int); }; struct D : P { using P::P; }; }",
        "namespace n { struct P { P(int); }; struct D : P {}; }",
        "void c() { n::D d(1); }",
        "using_declaration_removed",
    ),
    "namespace_using_type": Case(
        "namespace q { struct X {}; }\nnamespace p { using q::X; }",
        "namespace q { struct X {}; }\nnamespace p {}",
        "p::X c;",
        "using_declaration_removed",
    ),
    "namespace_using_function": Case(
        "namespace q { int h(); }\nnamespace p { using q::h; }",
        "namespace q { int h(); }\nnamespace p {}",
        "int c() { return p::h(); }",
        "using_declaration_removed",
    ),
    "using_directive": Case(
        "namespace q { int h(); }\nnamespace p { using namespace q; }",
        "namespace q { int h(); }\nnamespace p {}",
        "int c() { return p::h(); }",
        "using_declaration_removed",
    ),
    "redundant_using": Case(
        _P + "struct D : P { using P::g; };",
        _P + "struct D : P {};",
        "int c(D &d) { return d.g(7); }",
        None,
    ),
    "private_base_made_public": Case(
        _P + "struct D : private P { using P::g; };",
        _P + "struct D : P {};",
        "int c(D &d) { return d.g(7); }",
        None,
    ),
    "using_replaced_by_forwarder": Case(
        _P + "struct D : private P { using P::g; };",
        _P + "struct D : private P { int g(int x) { return P::g(x); } };",
        "int c(D &d) { return d.g(7); }",
        None,
    ),
    "using_replaced_by_definition": Case(
        "namespace q { inline int h() { return 1; } }\nnamespace p { using q::h; }",
        "namespace q { inline int h() { return 1; } }\n"
        "namespace p { inline int h() { return 1; } }",
        "int c() { return p::h(); }",
        None,
    ),
    # -- namespace aliases
    "alias_removed": Case(
        "namespace q { struct X {}; }\nnamespace p = q;",
        "namespace q { struct X {}; }",
        "p::X c;",
        "namespace_alias_changed",
    ),
    "alias_retargeted": Case(
        "namespace q { struct X { int a; }; }\nnamespace r { struct X { int b; }; }\n"
        "namespace p = q;",
        "namespace q { struct X { int a; }; }\nnamespace r { struct X { int b; }; }\n"
        "namespace p = r;",
        "int c(p::X &x) { return x.a; }",
        "namespace_alias_changed",
    ),
    "alias_becomes_namespace": Case(
        "namespace q { struct X {}; }\nnamespace p = q;",
        "namespace q { struct X {}; }\nnamespace p { struct X {}; }",
        "p::X c;",
        None,
    ),
    # -- hiding
    "overload_hides_base": Case(
        _P + "struct D : P {};",
        _P + "struct D : P { int g(const char *); };",
        "int c(D &d) { return d.g(7); }",
        "base_member_hidden",
    ),
    "overload_hides_grandparent": Case(
        _P + "struct M : P {};\nstruct D : M {};",
        _P + "struct M : P {};\nstruct D : M { int g(const char *); };",
        "int c(D &d) { return d.g(7); }",
        "base_member_hidden",
    ),
    "overload_with_using": Case(
        _P + "struct D : P {};",
        _P + "struct D : P { using P::g; int g(const char *); };",
        "int c(D &d) { return d.g(7); }",
        None,
    ),
    "override_is_not_hiding": Case(
        "struct P { virtual int g(int); };\nstruct D : P {};",
        "struct P { virtual int g(int); };\nstruct D : P { int g(int) override; };",
        "int c(D &d) { return d.g(7); }",
        None,
    ),
    # -- deleted overloads
    "deleted_function": Case(
        "int g(double);",
        "int g(double);\nint g(int) = delete;",
        "int c() { return g(7); }",
        "deleted_overload_added",
    ),
    "deleted_constructor": Case(
        "struct D { D(double); };",
        "struct D { D(double); D(int) = delete; };",
        "void c() { D d(7); }",
        "deleted_overload_added",
    ),
    "out_of_line_copy_constructor": Case(
        "struct D { D(const D&) {} };",
        "struct D { D(const D&); }; inline D::D(const D&) {}",
        "void c(const D& old) { D d(old); }",
        None,
    ),
    "deleted_temporary": Case(
        "struct S {};\nstruct D { int g(const S &); };",
        "struct S {};\nstruct D { int g(const S &); int g(S &&) = delete; };",
        "int c(D &d) { return d.g(S()); }",
        "deleted_overload_added",
    ),
    "deleted_template": Case(
        "int g(double);",
        "int g(double);\ntemplate <class T> int g(T) = delete;",
        "int c() { return g(7); }",
        "deleted_overload_added",
    ),
    "deleted_only_member": Case(
        "struct D { int a; };",
        "struct D { int a; void q(int) = delete; };",
        "int c(D &d) { return d.a; }",
        None,
    ),
    # -- template patterns no translation unit instantiates
    "function_template_removed": Case(
        "template <class T> T id(T x) { return x; }",
        "",
        "int c() { return id(7); }",
        "inline_function_removed",
    ),
    "function_template_return": Case(
        "template <class T> T h(T t) { return t; }",
        "template <class T> long h(T t) { return t; }",
        "void c() { int *p = 0; p = h(p); }",
        "func_return_changed",
    ),
    "function_template_return_with_a_cast_argument": Case(
        "enum class K { a, b }; template <class T, K k> struct M { T t; };\n"
        "template <class T> M<T, static_cast<K>(0)> h(T t) { return {t}; }",
        "enum class K { a, b }; template <class T, K k> struct M { T t; };\n"
        "template <class T> M<T, static_cast<K>(1)> h(T t) { return {t}; }",
        "M<int, K::a> c() { return h(1); }",
        "func_return_changed",
    ),
    "function_template_trailing_return": Case(
        "template <class T> auto h(T t) -> T * { return &t; }",
        "template <class T> auto h(T t) -> T { return t; }",
        "int *c() { return h(1); }",
        "func_return_changed",
    ),
    "function_template_parameter": Case(
        "template <class T> T id(T x) { return x; }",
        "template <class T> T id(T x, int) { return x; }",
        "int c() { return id(7); }",
        "header_only_function_params_changed",
    ),
    "alias_template_removed": Case(
        "template <class T> using Ptr = T *;", "", "Ptr<int> c;", "typedef_removed"
    ),
    "alias_template_target": Case(
        "template <class T> using Ptr = T *;",
        "template <class T> using Ptr = T;",
        "int c(Ptr<int> p) { return *p; }",
        "typedef_base_changed",
    ),
    "template_method_removed": Case(
        _BOX % "int g() { return 1; }",
        _BOX % "",
        "int c(Box<int> &b) { return b.g(); }",
        "inline_function_removed",
    ),
    "template_method_const_lost": Case(
        _BOX % "int g() const { return 1; }",
        _BOX % "int g() { return 1; }",
        "int c(const Box<int> &b) { return b.g(); }",
        "header_only_function_params_changed",
    ),
    "template_typedef_removed": Case(
        _BOX % "typedef int size_type;",
        _BOX % "",
        "Box<int>::size_type c;",
        "typedef_removed",
    ),
    "template_constructor": Case(
        _BOX % "Box(T);",
        _BOX % "Box(T *);",
        "void c() { Box<int> b(7); }",
        "header_only_function_params_changed",
    ),
    "class_template_removed": Case(_BOX % "", "", "Box<int> c;", "type_removed"),
    "template_field_removed": Case(
        "template <class T> struct Box { T value; T spare; };",
        "template <class T> struct Box { T value; };",
        "int c(Box<int> &b) { return b.spare; }",
        "type_field_removed",
    ),
    "template_overload_added": Case(
        "template <class T> int h(T) { return 1; }",
        "template <class T> int h(T) { return 1; }\n"
        "template <class T> int h(T *) { return 2; }",
        "int c() { return h(7); }",
        None,
    ),
    "template_private_member_removed": Case(
        "template <class T> struct Box { T value; private: int z() { return 1; } };",
        "template <class T> struct Box { T value; };",
        "int c(Box<int> &b) { return b.value; }",
        None,
    ),
    "template_parameter_renamed": Case(
        "template <class T> struct Box { typedef T type; T g(T x) const; T value; };",
        "template <class U> struct Box { typedef U type; U g(U y) const; U value; };",
        "int c(const Box<int> &b) { return b.g(7); }",
        None,
    ),
    "template_default_argument": Case(
        "template <class T> int h(T);",
        "template <class T> int h(T = T());",
        "int c() { int (*p)(int) = h<int>; return h(7) + p(7); }",
        None,
    ),
    # h(7) still compiles; the type of h<int> is another one.
    "template_defaulted_parameter": Case(
        "template <class T> int h(T);",
        "template <class T> int h(T, int = 0);",
        "int c() { int (*p)(int) = h<int>; return p(7); }",
        "header_only_function_params_changed",
    ),
    "template_constructors_renamed": Case(
        "template <class T> struct Box { Box(); Box(const Box &); ~Box(); T value; };",
        "template <class U> struct Box { Box(); Box(const Box &); ~Box(); U value; };",
        "int c(const Box<int> &b) { return Box<int>(b).value; }",
        None,
    ),
    "template_array_bound_renamed": Case(
        "template <class T> struct Box { template <int N> int g(T, int (&)[N]); };",
        "template <class U> struct Box { template <int M> int g(U, int (&)[M]); };",
        "int c(Box<int> &b, int (&a)[2]) { return b.g(1, a); }",
        None,
    ),
    # -- the call operator of a variable that holds a lambda
    "lambda_parameter_added": Case(
        "inline auto twice = [](int x) { return x * 2; };",
        "inline auto twice = [](int x, int) { return x * 2; };",
        "int c() { return twice(7); }",
        "header_only_function_params_changed",
    ),
    "lambda_body_and_name": Case(
        "namespace n { inline auto twice = [](int x) { return x * 2; }; }",
        "namespace n { inline auto twice = [](int y) { return y + y; }; }",
        "int c() { return n::twice(7); }",
        None,
    ),
}


def _compiles(directory: Path, header: str, client: str) -> bool:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "api.h").write_text(f"#pragma once\n{header}\nint anchor();\n")
    (directory / "client.cpp").write_text(f'#include "api.h"\n{client}\n')
    return (
        subprocess.run(
            ["g++", "-std=c++17", "-fsyntax-only", str(directory / "client.cpp")],
            capture_output=True,
            check=False,
        ).returncode
        == 0
    )


def report(root: Path, *, frontend: str, std: str = "c++17") -> dict[str, Any]:
    """The JSON report on the built ``old``/``new`` trees under *root*."""
    config = root / f"{frontend}.yml"
    config.write_text(f"compile:\n  std: {std}\n  frontend: {frontend}\n")
    done = subprocess.run(
        abicheck_command("compare")
        + [str(root / side / "liba.so") for side in ("old", "new")]
        + [f"-Hold={root / 'old/api.h'}", f"-Hnew={root / 'new/api.h'}"]
        + ["--config", str(config), "-o", "json=-"],
        capture_output=True,
        text=True,
        env=abicheck_env(),
        check=False,
    )
    assert done.stdout.startswith("{"), done.stderr
    parsed: dict[str, Any] = json.loads(done.stdout)
    return parsed


def compare(root: Path, *, frontend: str, std: str = "c++17") -> dict[str, set[str]]:
    """``{kind: symbols}`` of the :func:`report`."""
    found: dict[str, set[str]] = {}
    for change in report(root, frontend=frontend, std=std)["changes"]:
        found.setdefault(change["kind"], set()).add(change["symbol"])
    return found


def build(directory: Path, source: str, *flags: str) -> None:
    (directory / "lib.cpp").write_text(f'#include "api.h"\n{source}\n')
    subprocess.run(
        ["g++", "-shared", "-fPIC", "-s", *(flags or ("-std=c++17",))]
        + [str(directory / "lib.cpp"), "-o", str(directory / "liba.so")],
        check=True,
        capture_output=True,
    )


NAME_KINDS = {
    "using_declaration_removed",
    "namespace_alias_changed",
    "base_member_hidden",
    "deleted_overload_added",
    "inline_function_removed",
    "header_only_function_params_changed",
    "typedef_removed",
    "typedef_base_changed",
    "type_removed",
    "type_field_removed",
    "type_field_type_changed",
}


@pytest.mark.parametrize(
    ("name", "frontend"),
    [(name, frontend) for name in CASES for frontend in ("castxml", "clang")],
)
def test_source_only_name_follows_the_compiler(
    tmp_path: Path, name: str, frontend: str
) -> None:
    case = CASES[name]
    assert _compiles(tmp_path / "old", case.old, case.client)
    assert _compiles(tmp_path / "new", case.new, case.client) is (case.kind is None)
    for side in ("old", "new"):
        build(tmp_path / side, "int anchor() { return 1; }")

    found = compare(tmp_path, frontend=frontend)

    if case.kind is None:
        assert not NAME_KINDS & found.keys(), found
    else:
        assert case.kind in found


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
def test_lost_constinit_is_a_break_only_with_a_dynamic_initializer(
    tmp_path: Path, frontend: str
) -> None:
    """An old client reads the variable without running its initializer."""
    headers = {
        "old": "namespace n { extern constinit thread_local int x; }\nint anchor();\n",
        "new": "namespace n { extern thread_local int x; }\nint anchor();\n",
    }
    anchor = "\nint anchor() { return 1; }"
    client = '#include "api.h"\nint main() { return n::x == 3 ? 0 : 1; }\n'
    dynamic = "int seed() { return 3; }\nthread_local int n::x = seed();" + anchor
    static = "thread_local int n::x = 3;" + anchor
    for side, header in headers.items():
        (tmp_path / side).mkdir()
        (tmp_path / side / "api.h").write_text("#pragma once\n" + header)
    build(
        tmp_path / "old", "constinit thread_local int n::x = 3;" + anchor, "-std=c++20"
    )
    (tmp_path / "old/client.cpp").write_text(client)
    subprocess.run(
        ["g++", "-std=c++20", str(tmp_path / "old/client.cpp")]
        + [str(tmp_path / "old/liba.so"), "-o", str(tmp_path / "client")],
        check=True,
    )

    for source, broken in ((dynamic, True), (static, False)):
        build(tmp_path / "new", source, "-std=c++20")
        # The client recorded the library's path: serve the new build there.
        saved = (tmp_path / "old/liba.so").read_bytes()
        (tmp_path / "old/liba.so").write_bytes((tmp_path / "new/liba.so").read_bytes())
        status = subprocess.run([str(tmp_path / "client")], check=False).returncode
        (tmp_path / "old/liba.so").write_bytes(saved)
        assert (status != 0) is broken
        found = compare(tmp_path, frontend=frontend, std="c++20")
        assert ("tls_constant_initialization_lost" in found) is broken


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
def test_contract_attributes_are_compared(tmp_path: Path, frontend: str) -> None:
    plain = "int a(); void b(); int c(int); int same();"
    marked = (
        "[[nodiscard]] int a(); [[noreturn]] void b(); "
        "__attribute__((pure)) int c(int); [[nodiscard]] int same();"
    )
    body = "int a() { return 1; } void b() { throw 1; } int c(int x) { return x; }"
    for side, header in (
        ("old", plain.replace("int same", "[[nodiscard]] int same")),
        ("new", marked),
    ):
        (tmp_path / side).mkdir()
        (tmp_path / side / "api.h").write_text("#pragma once\n" + header)
        build(tmp_path / side, body + " int same() { return 1; }")

    found = compare(tmp_path, frontend=frontend)

    assert found["func_contract_attribute_added"] == {"_Z1av", "_Z1bv", "_Z1ci"}
    assert "func_contract_attribute_removed" not in found


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize(
    ("kind", "old", "new", "client"),
    [
        (
            "using_declaration_removed",
            "namespace a { struct S {}; } namespace b { using a::S; }",
            "namespace a { struct S {}; } namespace b {}",
            "b::S s;",
        ),
        (
            "namespace_alias_changed",
            "namespace v1 { enum { k = 1 }; } namespace v2 { enum { j = 2 }; } "
            "namespace cur = v1;",
            "namespace v1 { enum { k = 1 }; } namespace v2 { enum { j = 2 }; } "
            "namespace cur = v2;",
            "int c() { return cur::k; }",
        ),
        (
            "base_member_hidden",
            "struct B { int f(int); }; struct D : B { int g(); };",
            "struct B { int f(int); }; struct D : B { int g(); int f(const char *); };",
            "int c(D &d) { return d.f(1); }",
        ),
        (
            "deleted_overload_added",
            "int f(double);",
            "int f(double); int f(int) = delete;",
            "int c() { return f(1); }",
        ),
        (
            "enum_underlying_signedness_changed",
            "enum class E : int { a = 1 };",
            "enum class E : unsigned { a = 1 };",
            "constexpr int v{static_cast<__underlying_type(E)>(-1) < 0 ? 1 : -1};"
            " unsigned char c[v];",
        ),
    ],
)
def test_each_source_only_kind_names_a_client_that_stops_compiling(
    tmp_path: Path, frontend: str, kind: str, old: str, new: str, client: str
) -> None:
    assert _compiles(tmp_path / "old", old, client)
    assert not _compiles(tmp_path / "new", new, client)
    for side in ("old", "new"):
        build(tmp_path / side, "int anchor() { return 1; }")

    assert kind in compare(tmp_path, frontend=frontend)


_NODISCARD = {
    "class": "struct %s Status { int code; };\nStatus open_it();\n",
    "enumeration": "enum class %s Status { ok };\nStatus open_it();\n",
    "template": "template <class T> struct %s Status { T code; };\n"
    "Status<int> open_it();\n",
    "macro": "#define WUR %s\nnamespace n { struct WUR Status { int code; }; }\n"
    "n::Status open_it();\n",
}


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("lost", [False, True])
@pytest.mark.parametrize("shape", _NODISCARD)
def test_a_type_that_becomes_nodiscard(
    tmp_path: Path, frontend: str, shape: str, lost: bool
) -> None:
    """Oracle: whether g++ warns about a dropped result with each header."""
    attributes = ["", "[[nodiscard]]"]
    for side, attribute in zip(("old", "new"), attributes[:: -1 if lost else 1]):
        (tmp_path / side).mkdir()
        (tmp_path / side / "api.h").write_text(_NODISCARD[shape] % attribute)
        build(tmp_path / side, "decltype(open_it()) open_it() { return {}; }")
    client = '#include "api.h"\nint main() { open_it(); }\n'
    command = ["g++", "-std=c++17", "-fsyntax-only", "-xc++", "-"]
    warned = [
        "nodiscard"
        in subprocess.run(
            [*command, f"-I{tmp_path / side}"],
            input=client,
            text=True,
            capture_output=True,
            check=True,
        ).stderr
        for side in ("old", "new")
    ]
    assert warned == [lost, not lost]
    kind = f"func_contract_attribute_{'removed' if lost else 'added'}"
    assert kind in compare(tmp_path, frontend=frontend)
