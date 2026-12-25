"""Names that go on compiling, or seem to, after they changed what they name.

The rules of ``compare/{declaration_equality,short_names,reexported_names}``
and of the friend and base-member comparisons drop or demote a finding because
a caller is served by another declaration. Each group below holds edits where
that is so next to edits of the same shape where it is not. As in
``test_api_names_integration``, the outcome is measured: the client is built
against the old release, run with the new library and built again.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_api_names_integration import (
    Case,
    Side,
    misjudged,
    pytestmark,  # noqa: F401 -- the same toolchain gate
    read,
)


def _moved(before: str, after: str, client: str, decls: str = "") -> Case:
    """A declaration that went from ``a`` to ``b`` and is named ``a::`` still."""
    leaf = "f" if client.startswith("a::f") else "S"
    return Case(
        Side(f"namespace a {{ {before} }}"),
        Side(f"namespace b {{ {after} }} namespace a {{ using b::{leaf}; }}"),
        decls,
        client,
    )


def _versions(old: str, first: str, second: str) -> tuple[str, str]:
    """``v1`` alone, and ``v1`` beside the ``v2`` that is inline instead."""
    return (
        f"namespace n {{ inline namespace v1 {{ {old} }} }} ",
        f"namespace n {{ namespace v1 {{ {first} }} "
        f"inline namespace v2 {{ {second} }} }} ",
    )


def _beside(v1: str, v2: str, client: str) -> Case:
    old, new = _versions(v1, v1, v2)
    return Case(Side(old), Side(new), "", client)


def _not_inline(inner: str, kept: str, client: str, outside: str = "") -> Case:
    """``v1`` lost ``inline``; *kept* is what ``n`` says about it instead."""
    return Case(
        Side(f"namespace n {{ inline namespace v1 {{ {inner} }} {outside} }}"),
        Side(f"namespace n {{ namespace v1 {{ {inner} }} {kept} {outside} }}"),
        "",
        client,
    )


def _base(before: str, after: str, client: str) -> Case:
    """A derived class that declares a function its base has."""
    return Case(
        Side(f"struct B {{ {before} }}; struct D : B {{}};"),
        Side(f"struct B {{ {before} }}; struct D : B {{ {after} }};"),
        "",
        client,
    )


_S = "struct S { int x; };"
_F = "inline int f(int v) { return v; }"
_G = "int g(int v) { return v; }"
_XY, _YX = "struct S { int x; int y; };", "struct S { int y; int x; };"
_TAKES = 'extern "C" int g(n::S *);'
_READS = "int g(n::S *s) { return s->x; }"
_FILLED = "[] { n::S s; s.x = 6; s.y = 4; return g(&s); }()"
_PEEK = "class P { public: static int g(const C &c) { return c.v; } };"


def _shared(v1: str, v2: str, header: str, source: str, client: str) -> Case:
    old, new = _versions(v1, v1, v2)
    return Case(Side(old + header, source), Side(new + header, source), "", client)


def _befriended(before: str, after: str, client: str, source: str = "") -> Case:
    return Case(Side(before, source), Side(after, source), "", client)


def _granted(prefix: str, client: str = _PEEK, source: str = "") -> Case:
    header = prefix + "class C { public: C(); private: %sint v; };"
    body = "C::C() : v(4) {} " + source
    return Case(
        Side(header % "friend class P; ", body),
        Side(header % "", body),
        client,
        "P::g(C())",
    )


CASES: dict[str, Case] = {
    # -- a function that moved, with a using-declaration left behind
    "moved_function": _moved(_F, _F, "a::f(3)"),
    "moved_function_with_another_result": _moved(
        _F, "inline void f(int) {}", "a::f(3)"
    ),
    "moved_function_now_deleted": _moved(_F, "int f(int) = delete;", "a::f(3)"),
    "moved_function_without_its_default": _moved(
        "inline int f(int v = 4) { return v; }", _F, "a::f()"
    ),
    "moved_function_without_its_body": _moved(
        _F, '__attribute__((visibility("hidden"))) int f(int v);', "a::f(3)"
    ),
    # -- a class that moved the same way
    "moved_class_with_members": _moved(
        "struct S { int x; struct I { int k; }; int g(int q = 2) const { return q; } };",
        "struct S { int x; struct I { int k; }; int g(int q = 2) const { return q; } };",
        "a::S{3}.g() + a::S::I{1}.k",
    ),
    "moved_class_whose_method_changed": _moved(
        "struct S { int x; int g() { return x; } };",
        "struct S { int x; void g() {} };",
        "a::S{3}.g()",
    ),
    "moved_class_whose_field_is_private": _moved(
        "struct S { int x; };",
        "class S { int x; };",
        "[] { a::S s; return s.x = 2; }()",
    ),
    "moved_class_that_cannot_be_copied": _moved(
        "struct S { int x; S() { x = 1; } };",
        "struct S { int x; S() { x = 1; } S(const S &) = delete; };",
        "[] { a::S s; a::S t = s; return t.x; }()",
    ),
    "moved_class_without_its_friend": _moved(
        "class S { int x = 1; friend class P; };",
        "class S { int x = 1; };",
        "a::P::g(a::S())",
        "namespace a { class P { public: static int g(const S &s) { return s.x; } }; }",
    ),
    "moved_class_a_c_function_takes": Case(
        Side(
            'namespace a { struct S { int x; }; } extern "C" int g(const a::S *);',
            "int g(const a::S *s) { return s->x; }",
        ),
        Side(
            "namespace b { struct S { int x; }; } namespace a { using b::S; } "
            'extern "C" int g(const a::S *);',
            "int g(const a::S *s) { return s->x; }",
        ),
        "",
        "[] { a::S s; s.x = 6; return g(&s); }()",
    ),
    "moved_enumeration_without_its_enumerators": _moved(
        "enum S { X = 2 };", "enum S { X = 2 };", "a::X"
    ),
    # -- a version namespace added beside the old one
    "version_beside_alike": _beside(
        _S + _F + "template <class T> T h(T v) { return v; }",
        _S + _F + "template <class T> T h(T v) { return v; }",
        "n::f(n::S{3}.x) + n::h(1)",
    ),
    "version_beside_with_another_result": _beside(
        _F, 'inline const char *f(int v) { return "a" + v; }', "n::f(1) * 2"
    ),
    "version_beside_without_a_method": _beside(
        "struct S { int x; int g() { return 1; } };", _S, "n::S{1}.g()"
    ),
    "version_beside_with_another_enumerator": _beside(
        "enum class S { A = 1 };", "enum class S { B = 1 };", "n::S::A"
    ),
    "version_beside_with_another_template": _beside(
        "template <class T> struct S { T x; };",
        "template <class T> struct S { T y; };",
        "n::S<int>{1}.x",
    ),
    "version_beside_a_c_function_takes": _shared(_XY, _XY, _TAKES, _READS, _FILLED),
    "version_beside_laid_out_differently": _shared(_XY, _YX, _TAKES, _READS, _FILLED),
    "version_beside_returned_by_value": Case(
        Side(
            f"namespace n {{ inline namespace v1 {{ {_XY} }} S mk(); }}",
            "n::S n::mk() { return {1, 2}; }",
        ),
        Side(
            f"namespace n {{ namespace v1 {{ {_XY} }} "
            f"inline namespace v2 {{ {_YX} }} S mk(); }}",
            "n::S n::mk() { return {2, 1}; }",
        ),
        "",
        "n::mk().x * 10 + n::mk().y",
    ),
    "two_inline_versions": Case(
        Side(f"namespace n {{ inline namespace v1 {{ {_F} }} }}"),
        Side(
            f"namespace n {{ inline namespace v1 {{ {_F} }} "
            f"inline namespace v2 {{ {_F} }} }}"
        ),
        "",
        "n::f(3)",
    ),
    # -- a namespace that is no longer inline
    "using_declarations_instead": _not_inline(
        _S + "inline int f(S s) { return s.x; }",
        "using v1::S; using v1::f;",
        "n::f(n::S{3})",
    ),
    "using_declaration_of_one_name": _not_inline(
        _S + "inline int f(S s) { return s.x; }", "using v1::S;", "n::f(n::S{3})"
    ),
    "directive_behind_another_overload": _not_inline(
        _F,
        "using namespace v1;",
        "n::f(3)",
        "inline int f(const char *) { return 1; }",
    ),
    "directive_and_argument_lookup": _not_inline(
        _S, "using namespace v1;", "h(n::S{3})", "inline int h(v1::S s) { return s.x; }"
    ),
    "enumerator_of_an_unscoped_enumeration": _not_inline(
        "enum E { A = 2 };", "using v1::E;", "n::A"
    ),
    "function_of_a_nested_namespace": _not_inline(
        f"namespace w {{ {_F} }}", "", "n::w::f(3)"
    ),
    # -- friends
    "friend_that_lost_its_body": _befriended(
        "struct S { int x; friend int g(S s) { return s.x; } };",
        'struct S { int x; }; __attribute__((visibility("hidden"))) int g(S s);',
        "g(S{2})",
    ),
    "friend_of_another_class": _befriended(
        "struct S { int x; friend int g(const S &s) { return s.x; } };",
        "struct S { int x; }; struct T { friend int g(const S &s) { return s.x; } };",
        "g(S{2})",
    ),
    "function_that_became_a_hidden_friend": _befriended(
        "namespace n { struct S { int x; }; inline int g(S s) { return s.x; } }",
        "namespace n { struct S { int x; friend int g(S s) { return s.x; } }; }",
        "n::g(n::S{2})",
    ),
    "function_befriended_beside_its_declaration": _befriended(
        "namespace n { struct S { int x; }; int g(const S &s); }",
        "namespace n { struct S { int x; friend int g(const S &s); }; "
        "int g(const S &s); }",
        "n::g(n::S{2})",
        "int n::g(const n::S &s) { return s.x; }",
    ),
    "friend_template_dropped": _befriended(
        "struct S { int x; template <class T> friend int g(S s, T) { return s.x; } };",
        _S,
        'g(S{2}, "a")',
    ),
    "friend_of_a_class_template_dropped": _befriended(
        "template <class T> struct S { T x; friend int g(S s) { return s.x; } };",
        "template <class T> struct S { T x; };",
        "g(S<int>{2})",
    ),
    "declared_class_no_longer_befriended": _granted("class P; "),
    "class_named_by_an_unrelated_export": _granted(
        "namespace z { int P(); } ", source="int z::P() { return 1; }"
    ),
    "friend_of_a_class_template": Case(
        Side("template <class T> class C { T v = 3; friend class P; };"),
        Side("template <class T> class C { T v = 3; };"),
        "class P { public: static int g(const C<int> &c) { return c.v; } };",
        "P::g(C<int>())",
    ),
    # -- a member class and who may use it
    "member_class_now_private": _befriended(
        "struct O { struct I { int k; }; int z; };",
        "struct O { private: struct I { int k; }; public: int z; };",
        "O::I{3}.k",
    ),
    # -- a derived class that declares its base's function
    "redeclared_alike": _base(
        "int f(int a, int b = 2) { return a + b; }",
        "int f(int x, int y = 2) { return x * y; }",
        "D().f(3)",
    ),
    "redeclared_with_another_result": _base(
        _G.replace("g", "f"), "void f(int) {}", "D().f(1)"
    ),
    "redeclared_deleted": _base(
        _G.replace("g", "f"), "int f(int) = delete;", "D().f(1)"
    ),
    "redeclared_not_static": _base(
        "static int f(int v) { return v; }", _G.replace("g", "f"), "D::f(1)"
    ),
    "redeclared_without_the_default": _base(
        "int f(int v = 4) { return v; }", _G.replace("g", "f"), "D().f()"
    ),
    "overloads_of_a_second_base": Case(
        Side(
            "struct B1 { int f(long) { return 1; } }; "
            "struct B2 { int f(int) { return 2; } }; "
            "struct D : B1, B2 { using B1::f; };"
        ),
        Side(
            "struct B1 { int f(long) { return 1; } }; "
            "struct B2 { int f(int) { return 2; } }; "
            "struct D : B1, B2 { using B1::f; using B2::f; };"
        ),
        "",
        "D().f(1)",
        "overload_added",
    ),
}


@pytest.mark.parametrize("name", CASES)
def test_the_verdict_matches_the_measured_client(tmp_path: Path, name: str) -> None:
    assert misjudged(tmp_path, CASES[name]) == []


#: Edits whose answer is not the measured one yet: the case, its outcome and
#: what CastXML and clang say.
GAPS = {
    "a_using_declaration_that_makes_a_call_ambiguous": (
        Case(
            Side("struct B { int f(int) { return 1; } }; "
                 "struct D : B { int f(long) { return 2; } };"),
            Side("struct B { int f(int) { return 1; } }; "
                 "struct D : B { using B::f; int f(long) { return 2; } };"),
            "",
            "D().f(1.5)",
        ),
        "rejects",
        ("COMPATIBLE_WITH_RISK", "COMPATIBLE_WITH_RISK"),
    ),
    "a_member_initializer_in_a_class_a_union_holds": (
        Case(
            Side("struct V { int a; };"),
            Side("struct V { int a = 1; };"),
            "union U { V v; int i; };",
            "[] { U u; u.i = 3; return u.i; }()",
        ),
        "rejects",
        ("COMPATIBLE", "COMPATIBLE"),
    ),
    "an_inline_function_that_lost_its_body": (
        Case(Side("inline int g(int v) { return v; }"), Side("int g(int v);"), "", "g(1)"),
        "rejects",
        ("COMPATIBLE_WITH_RISK", "COMPATIBLE_WITH_RISK"),
    ),
    "a_class_that_moved_behind_a_directive": (
        Case(
            Side("namespace a { struct S { int x; }; }"),
            Side("namespace b { struct S { int x; }; } "
                 "namespace a { using namespace b; }"),
            "",
            "a::S{6}.x",
        ),
        "accepts",
        ("API_BREAK", "API_BREAK"),
    ),
    "a_private_class_handed_out_and_not_copied": (
        _befriended(
            "class O { struct I { int k; }; "
            "public: static I &r() { static I i{3}; return i; } };",
            "class O { struct I { int k; I(int v) : k(v) {} I(const I &) = delete; }; "
            "public: static I &r() { static I i{3}; return i; } };",
            "[] { auto i = O::r(); return i.k; }()",
        ),
        "rejects",
        ("API_BREAK", "COMPATIBLE_WITH_RISK"),
    ),
}  # fmt: skip


@pytest.mark.known_gap_canary
@pytest.mark.parametrize("name", GAPS)
def test_an_edit_of_a_name_that_is_graded_wrongly(tmp_path: Path, name: str) -> None:
    case, outcome, verdicts = GAPS[name]
    measured, answers = read(tmp_path, case)
    assert measured == outcome
    given = {backend: verdict for backend, (verdict, _) in answers.items()}
    assert given == dict(zip(("castxml", "clang"), verdicts, strict=True)), answers
