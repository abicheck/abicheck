# SPDX-License-Identifier: Apache-2.0
"""Sibling inputs of ``test_template_uses_integration``, judged the same way.

Each case hides the reason a client breaks one step further from the template
the header edit touches: in an argument of the instance, behind a namespace, in
a written specialization, or in a template parameter no function type names.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_source_names_integration import pytestmark as _TOOLS
from tests.test_template_uses_integration import (
    _BOX,
    _KEPT,
    _ORDER,
    Case,
    _build_sides,
    _client,
    _required,
    _run,
    _verdict,
    dropped,
    retargeted,
)

pytestmark = [pytest.mark.integration, *_TOOLS]


def instance(old: str, new: str, body: str, argument: str = "P", **more: bool) -> Case:
    """``extern template struct A<argument>;`` dropped, with *old* and *new*
    before the unchanged ``A``."""
    source = (
        "template <class T> int A<T>::get() const { return a; }\n"
        f"template struct A<{argument}>;"
    )
    return Case(
        f"{old}\n{_BOX % body}extern template struct A<{argument}>;",
        f"{new}\n{_BOX % body}",
        f"A<{argument}> v; v.a = 3; v.b = 4; r = v.get();",
        source,
        source,
        **more,  # type: ignore[arg-type]
    )


_FIRST = "T c; int a; int b;"
_CALLED = "constexpr int n() { return %d; }\ntemplate <class T> struct P { T c[sizeof(T) * n()]; };"
_NAMESPACES = "%snamespace v1 { struct I { int q; }; }\n%snamespace v2 { struct I { int q, w; }; }\n"
_NESTED = "namespace m { struct Q { int q; }; }\nnamespace n { struct Q { int %s; }; }"

ARGUMENTS = {
    "field_type": instance(_CALLED % 2, _CALLED % 5, _FIRST, "P<int>"),
    "constant_function": instance(
        "struct P { static constexpr int n() { return 2; } };",
        "struct P { static constexpr int n() { return 5; } };",
        "int c[T::n()]; int a; int b;",
    ),
    "constant": instance(
        "struct P { static const int n = 2; };",
        "struct P { static const int n = 5; };",
        "int c[T::n]; int a; int b;",
    ),
    "member_type": instance(
        "struct P { typedef int V; };",
        "struct P { typedef long V; };",
        "typename T::V c; int a; int b;",
    ),
    "one_of_two_namespaces": instance(
        _NESTED % "q", _NESTED % "q, w", _FIRST, "n::Q"
    ),
    "control_two_namespaces": instance(
        _NESTED % "q", _NESTED % "q", _FIRST, "n::Q", control=True
    ),
    "control_two_words": instance("", "", _FIRST, "unsigned long long", control=True),
}  # fmt: skip

_THROUGH = (
    "namespace n1 { struct I { int q; }; }\nnamespace n2 { struct I { int q, w; }; }\n"
    "namespace l { %s template <class T> struct Q { I i; T x; }; }\n"
) + _BOX % "l::Q<T> i; T a; int b;"
_ORDERED = "typedef int I;\nnamespace l { %s }\n" + _BOX % "l::Q<T> i; T a; int b;"

LOOKUP = {
    "inline_namespace": dropped(
        _NAMESPACES % ("inline ", "") + _BOX % "I i; T a; int b;",
        _NAMESPACES % ("", "inline ") + _BOX % "I i; T a; int b;",
    ),
    "using_directive": dropped(
        _THROUGH % "using namespace n1;", _THROUGH % "using namespace n2;"
    ),
    "using_declaration": dropped(_THROUGH % "using n1::I;", _THROUGH % "using n2::I;"),
    "hidden_only_later": dropped(
        _ORDERED % "template <class T> struct Q { I i; T a; }; typedef long I;",
        _ORDERED % "typedef long I; template <class T> struct Q { I i; T a; };",
    ),
    "called_bound": dropped(
        "constexpr int n() { return 2; }\n"
        + _BOX % "T a; int c[sizeof(T) * n()]; int b;",
        "constexpr int n() { return 5; }\n"
        + _BOX % "T a; int c[sizeof(T) * n()]; int b;",
        reads="b",
    ),
}

_AUTO = "template <class T> struct A { T a; int b; auto get() const { %s } };"
_EXTERN = " extern template struct A<int>;"
_USE = "A<int> v; v.a = 3; v.b = 4; r = v.get();"
_WIDER = "volatile int z = 9; double d = a + 0.5; z = z + 1; return d + (z - 10);"

_DEFINED = "template struct A<int>;"
_DEDUCED = Case(_AUTO % "return a;" + _EXTERN, _AUTO % _WIDER, _USE, _DEFINED, _DEFINED)
RETURNS = {
    "control_deduced": Case(
        _AUTO % "return a;" + _EXTERN,
        _AUTO % "return a;",
        _USE,
        _DEFINED,
        _DEFINED,
        control=True,
    ),
}

_MEMBER = "template <class T> struct Tr { typedef %s V; };\n"
_WRITTEN = "template <> struct Tr<int> { typedef %s V; };\n"
_READS = (
    "template <class T> int f(typename Tr<T>::V *p) { return p[0] == 0 ? 1 : 2; }\n"
)
_DECLARED = (
    "template <class T> int f(typename Tr<T>::V *);\nextern template int f<int>(%s *);"
)
_VIRTUAL = "struct I { virtual V<int> %sm() = 0; virtual ~I() {} };\nI *make();"


def specialized(old: str, new: str, uses: str = "Tr<int>::V f();") -> Case:
    int_first = "double" not in old
    sources = ("int f() { return 3; }", "double f() { return 3; }")
    return Case(old + uses, new + uses, "r = f();", *sources[:: 1 if int_first else -1])


ALIASES = {
    "pure_virtual": retargeted(
        "A<T>", "B<T>", _VIRTUAL % "", "r = make()->m().a;",
        "struct J : I { V<int> m() { V<int> v; v.a = 3; v.b = 4; return v; } };\n"
        "I *make() { return new J; }",
    ),
    "pure_virtual_pointer": retargeted(
        "A<T>", "B<T>", _VIRTUAL % "*", "r = make()->m()->a;",
        "struct J : I { V<int> v; V<int> *m() { v.a = 3; v.b = 4; return &v; } };\n"
        "I *make() { return new J; }",
    ),
    "one_of_two_same_leaves": retargeted(
        "A<T>", "B<T>",
        "struct X { typedef V<int> R; }; struct Y { typedef int R; }; X::R f();",
        "r = f().a;", "X::R f() { V<int> v; v.a = 3; v.b = 4; return v; }",
    ),
    "in_a_specialization": retargeted(
        "A<T>", "B<T>",
        "template <class T> struct Tr { typedef int R; };\n"
        "template <> struct Tr<char> { typedef V<int> R; };\nTr<char>::R f();",
        "r = f().a;", "Tr<char>::R f() { V<int> v; v.a = 3; v.b = 4; return v; }",
    ),
    "instance_parameter": Case(
        _MEMBER % "int" + _DECLARED % "int", _MEMBER % "long" + _DECLARED % "long",
        "int a[2] = {0, 1}; r = f<int>(a);",
        _READS + "template int f<int>(int *);", _READS + "template int f<int>(long *);",
    ),
    "specialization_edited": specialized(
        _MEMBER % "int" + _WRITTEN % "int", _MEMBER % "int" + _WRITTEN % "double"
    ),
    "specialization_added": specialized(
        _MEMBER % "T", _MEMBER % "T" + _WRITTEN % "double"
    ),
    "specialization_removed": specialized(
        _MEMBER % "T" + _WRITTEN % "double", _MEMBER % "T"
    ),
    "partial_specialization": Case(
        _MEMBER % "int" + "template <class T> struct Tr<T *> { typedef int V; };",
        _MEMBER % "int" + "template <class T> struct Tr<T *> { typedef long V; };",
        "Tr<int *>::V x = 1; int *p = &x; r = *p;",
    ),
}  # fmt: skip


def heads(old: str, new: str, client: str, *, control: bool = False) -> Case:
    text = "template <%s"
    return Case(
        text % old, text % new, client, control=control,
        std="c++20" if "sizeof..." in new or "concept" in new else "c++17",
    )  # fmt: skip


_ONE = "{ return 1; }"

PARAMETERS = {
    "added": heads(f"class A> int f(A) {_ONE}", f"class A, class B> int f(A) {_ONE}", "r = f(1);"),
    "removed": heads(
        f"class A, class B = int> int f(A) {_ONE}", f"class A> int f(A) {_ONE}", "r = f<int, long>(1);"
    ),
    "type_to_constant": heads(f"class A> int f() {_ONE}", f"int A> int f() {_ONE}", "r = f<int>();"),
    "sign": heads(f"int N> int f() {_ONE}", f"unsigned N> int f() {_ONE}", "r = f<-1>();"),
    "sign_of_a_class": heads(
        "int N> struct A { int x; };", "unsigned N> struct A { int x; };", "A<-1> a; a.x = 1; r = a.x;"
    ),
    "width_of_a_class": heads(
        "int N> struct A { int x; };", "char N> struct A { int x; };", "A<300> a; a.x = 1; r = a.x;"
    ),
    "same_type_overload": heads(
        f"int N> int f() {_ONE}", f"int N> int f() {_ONE} template <unsigned N> int f() {_ONE}", "r = f<1>();"
    ),
    "static_lost": Case(
        f"struct S {{ template <class T> static int g(T) {_ONE} }};",
        f"struct S {{ template <class T> int g(T) {_ONE} }};", "r = S::g(1);",
    ),
    "constrained_pack": heads(
        f"class A, class B> int f(A, B) {_ONE}",
        f"class... A> requires (sizeof...(A) == 1) int f(A...) {_ONE}", "r = f(1.0, 2.0);",
    ),
    "default_joins_an_overload": heads(
        f"class A> int f(A) {_ONE} template <class A> int f(A, int) {_ONE}",
        f"class A> int f(A) {_ONE} template <class A> int f(A, int = 0) {_ONE}", "r = f(1);",
    ),
    "narrowed_by_a_list": Case(
        "#include <initializer_list>\nstruct A { int n; A(double) : n(2) {} };",
        "#include <initializer_list>\nstruct A { int n; A(double) : n(2) {} "
        "A(std::initializer_list<int> l) : n(3) {} };", "A a{1.0}; r = a.n;",
    ),
    "control_defaulted": heads(
        f"class A> int f(A) {_ONE}", f"class A, class B = int> int f(A) {_ONE}", "r = f(1);", control=True
    ),
    "control_wider": heads(f"int N> int f() {_ONE}", f"long N> int f() {_ONE}", "r = f<-1>();", control=True),
    "control_defined_later": Case(
        f"struct S {{ template <class T> int g(T) {_ONE} }};",
        f"struct S {{ template <class T> int g(T); }};\ntemplate <class T> int S::g(T) {_ONE}",
        "S s; r = s.g(1);", control=True,
    ),
    "deleted_specialization": heads(
        f"class T> int f(T) {_ONE}",
        f"class T> int f(T) {_ONE} template <> int f<double>(double) = delete;", "r = f(1.0);",
    ),
}  # fmt: skip

_PRIMARY = (
    "template <class T> struct A { T a; int g() { return 1; } "
    "template <class U> void m(U); struct N {}; };\n"
)
_GONE = "int h() { return 1; } "


def written(old: str, new: str, client: str, *, control: bool = False) -> Case:
    return Case(_PRIMARY + old, _PRIMARY + new, client, control=control)


MEMBERS = {
    "explicit_without_a_function": written(
        "", "template <> struct A<int> { int a; };", "A<int> v; r = v.g();"
    ),
    "partial_without_a_function": written(
        "", "template <class T> struct A<T *> { T *a; };", "A<int *> v; r = v.g();"
    ),
    "partial_that_lost_a_function": written(
        f"template <class T> struct A<T *> {{ {_GONE}T *a; }};",
        "template <class T> struct A<T *> { T *a; };",
        "A<int *> v; r = v.h();",
    ),
    "partial_that_hid_a_function": written(
        f"template <class T> struct A<T *> {{ {_GONE}T *a; }};",
        f"template <class T> struct A<T *> {{ T *a; private: {_GONE}}};",
        "A<int *> v; r = v.h();",
    ),
    "explicit_without_an_alias": Case(
        "template <class T> struct A { typedef T V; };",
        "template <class T> struct A { typedef T V; }; template <> struct A<int> {};",
        "A<int>::V v = 1; r = v;",
    ),
    "control_same_members": written(
        "",
        "template <> struct A<int> { int a; int g() { return 1; } "
        "template <class U> void m(U); struct N {}; private: int extra; };",
        "A<int> v; r = v.g();",
        control=True,
    ),
}

CASES = {**ARGUMENTS, **LOOKUP, **RETURNS, **ALIASES, **PARAMETERS, **MEMBERS}


@pytest.mark.parametrize("name", CASES)
def test_a_measured_client_bounds_the_verdict(tmp_path: Path, name: str) -> None:
    case = CASES[name]
    _build_sides(tmp_path, case)
    required = _required(tmp_path, case)
    assert (required == "NO_CHANGE") is case.control, required
    for frontend in ("castxml", "clang"):
        verdict, kinds = _verdict(tmp_path, frontend, case.std)
        if case.control:
            assert _ORDER.index(verdict) <= _ORDER.index("COMPATIBLE_WITH_RISK"), kinds
        else:
            assert _ORDER.index(verdict) >= _ORDER.index(required), (frontend, kinds)


def test_a_deduced_return_type_is_not_the_old_one(tmp_path: Path) -> None:
    """Only the clang backend states that the old header instantiated it."""
    _build_sides(tmp_path, _DEDUCED)
    assert _required(tmp_path, _DEDUCED) == "BREAKING"
    assert _verdict(tmp_path, "clang", _DEDUCED.std)[0] == "BREAKING"


# -- an addition a rebuilt client selects

_SPECIALIZED = "function_template_specialization_added"
_LISTED = "initializer_list_constructor_added"
_HOLDER = "template <class T> struct A { %s };\n"
_PAIR = "%sstruct %s { int n; %s(int a, int b) : n(a + b) {} %s };\n"
_LIST = "A(std::initializer_list<int> l) : n((int)l.size()) {}"
_CONVERTS = "struct B { operator int() const { return 5; } };\n"


def listed(before: str, name: str, client: str, added: str = _LIST) -> Case:
    old, new = (
        "#include <initializer_list>\n" + _PAIR % (before, name, "A", text)
        for text in ("", added)
    )
    return Case(old, new, client)


SELECTIONS = {
    "constructor": (_SPECIALIZED, Case(
        _HOLDER % "int n; A(T) : n(1) {}",
        _HOLDER % "int n; A(T) : n(1) {}" + "template <> inline A<int>::A(int) : n(2) {}",
        "A<int> a(1); r = a.n;",
    )),
    "member_of_a_nested_class": (_SPECIALIZED, Case(
        _HOLDER % "struct B { int g() { return 1; } };",
        _HOLDER % "struct B { int g() { return 1; } };"
        + "template <> inline int A<int>::B::g() { return 2; }",
        "A<int>::B b; r = b.g();",
    )),
    "nested_class": ("class_template_specialization_changed", Case(
        _HOLDER % "struct B { int g() { return 1; } };",
        _HOLDER % "struct B { int g() { return 1; } };"
        + "template <> struct A<int>::B { int g() { return 2; } };",
        "A<int>::B b; r = b.g();",
    )),
    "template_beside_a_function": ("overload_added", Case(
        "inline int f(double) { return 1; }",
        "inline int f(double) { return 1; }\ntemplate <class T> int f(T) { return 2; }",
        "r = f(1);",
    )),
    "list_of_a_template": (_LISTED, listed(
        "", "A", "A a{3, 4}; r = a.n;",
        "template <class U> A(std::initializer_list<U> l) : n((int)l.size()) {}",
    )),
    "list_of_a_specialization": (_LISTED, listed(
        "template <class T> struct A;\ntemplate <> ", "A<int>", "A<int> a{3, 4}; r = a.n;",
    )),
    "list_beside_an_inherited_conversion": (_LISTED, Case(
        f"#include <initializer_list>\n{_CONVERTS}struct A : B {{ int n = 7; A() {{}} }};",
        f"#include <initializer_list>\n{_CONVERTS}struct A : B {{ int n = 7; A() {{}} {_LIST} }};",
        "A a; A b{a}; r = b.n;",
    )),
}  # fmt: skip


@pytest.mark.parametrize("name", SELECTIONS)
def test_a_rebuilt_client_that_selects_an_addition_is_told(
    tmp_path: Path, name: str
) -> None:
    kind, case = SELECTIONS[name]
    old, new = tmp_path / "old", tmp_path / "new"
    _build_sides(tmp_path, case)
    assert _client(old, case)
    before = _run(old, old)
    assert _run(old, new) == before
    assert _client(new, case)
    assert _run(new, new) != before
    for frontend in ("castxml", "clang"):
        assert kind in _verdict(tmp_path, frontend, case.std)[1], frontend


# -- a bound, a condition or a constant written another way

_DEDUCES = "template <class T> struct A { T a; int b; auto get() const { %s } };\n"
_DOUBLE = "volatile int z = 9; double d = a + 0.5; z = z + 1; return d + (z - 10);"
_INSTANTIATED = "template struct A<int>;"
_BOUNDED = "template <C T> int f(T) { return 1; }"
_ARRAY = "template <class T, int N> struct A { T a[N]; };\n"


def _bound(old: str, new: str, *, control: bool = False) -> Case:
    concept = "template <class T> concept C = %s;\n" + _BOUNDED
    return Case(
        concept % old,
        concept % new,
        "r = f(1.0);",
        control=control,
        std="c++20",
    )


def _macro(old: str, new: str, *, control: bool = False) -> Case:
    box = "\ntemplate <class T> struct B { int n; E B(T v) : n(v) {} };"
    return Case(
        f"#define E {old}{box}",
        f"#define E {new}{box}",
        "B<int> b = 1; r = b.n;",
        control=control,
        std="c++20",
    )


def _constant(old: str, new: str, *, control: bool = False) -> Case:
    return Case(
        f"{_ARRAY}template <class T> using P = A<T, {old}>;",
        f"{_ARRAY}template <class T> using P = A<T, {new}>;",
        "P<int> v; int (&a)[4] = v.a; a[0] = 1; r = a[0];",
        control=control,
    )


def _abbreviated(old: str, new: str, call: str, *, control: bool = False) -> Case:
    return Case(
        f"inline int f({old}) {{ return 1; }}",
        f"inline int f({new}) {{ return 1; }}",
        f"r = f({call});",
        control=control,
        std="c++20",
    )


REWRITTEN = {
    "equality_bound": _bound("sizeof(T) <= 8", "sizeof(T) == 4"),
    "another_equality": _bound("sizeof(T) == 8", "sizeof(T) == 4"),
    "opposite_bound": _bound("sizeof(T) >= 8", "sizeof(T) <= 4"),
    "explicit_behind_a_macro": _macro(
        "explicit(sizeof(T) > 4)", "explicit(sizeof(T) > 2)"
    ),
    "explicit_macro_with_no_condition_before": _macro("", "explicit(sizeof(T) > 2)"),
    "size_as_another_constant": _constant("sizeof(int)", "8"),
    "control_size_as_a_constant": _constant("sizeof(int)", "4", control=True),
    "control_product_of_sizes": _constant(
        "2 * sizeof(short)", "sizeof(float)", control=True
    ),
    "abbreviated_with_fewer": _abbreviated("auto a, auto b", "auto a", "1, 2"),
    "control_abbreviated_pack": _abbreviated(
        "auto a, auto b", "auto... a", "1, 2", control=True
    ),
    "control_abbreviated_pointer_pack": _abbreviated(
        "auto a, auto *b", "auto a, auto *...b", "1, &r", control=True
    ),
    "control_abbreviated_written_out": Case(
        "inline int f(auto a, int b) { return 1; }",
        "template <class T> inline int f(T a, int b) { return 1; }",
        "r = f(1, 2) + f<long>(1, 2);",
        control=True,
        std="c++20",
    ),
}


@pytest.mark.parametrize("name", REWRITTEN)
def test_a_rewritten_template_is_judged_by_its_meaning(
    tmp_path: Path, name: str
) -> None:
    case = REWRITTEN[name]
    _build_sides(tmp_path, case)
    required = _required(tmp_path, case)
    assert (required == "NO_CHANGE") is case.control, required
    for frontend in ("castxml", "clang"):
        verdict, kinds = _verdict(tmp_path, frontend, case.std)
        if case.control:
            assert _ORDER.index(verdict) <= _ORDER.index("COMPATIBLE_WITH_RISK"), kinds
        else:
            assert _ORDER.index(verdict) >= _ORDER.index(required), (frontend, kinds)


@pytest.mark.parametrize("name", ["equality", "wider"])
def test_a_relaxed_condition_is_a_risk(tmp_path: Path, name: str) -> None:
    case = {
        "equality": _bound("sizeof(T) == 8", "sizeof(T) <= 8", control=True),
        "wider": _macro("explicit(sizeof(T) > 4)", "explicit(sizeof(T) > 8)", control=True),
    }[name]  # fmt: skip
    _build_sides(tmp_path, case)
    assert _required(tmp_path, case) == "NO_CHANGE"
    for frontend in ("castxml", "clang"):
        assert _verdict(tmp_path, frontend, case.std)[0] == "COMPATIBLE_WITH_RISK"


@pytest.mark.parametrize("member", [False, True])
def test_a_template_that_loses_noexcept_is_reported(
    tmp_path: Path, member: bool
) -> None:
    """Losing it is a risk by the taxonomy, as for a function that is no template:
    only a caller that stores it as ``noexcept`` or tests it is rejected."""
    pattern = "template <class A> int f(A) %s { return 1; }"
    use = "int (*p)(int) noexcept = f<int>; r = p(1);"
    if member:
        pattern = "template <class A> struct S { int f(A) %s { return 1; } };"
        use = "int (S<int>::*p)(int) noexcept = &S<int>::f; r = (S<int>().*p)(1);"
    case = Case(pattern % "noexcept", pattern % "", use)
    _build_sides(tmp_path, case)
    assert _required(tmp_path, case) == "API_BREAK"
    for frontend in ("castxml", "clang"):
        verdict, kinds = _verdict(tmp_path, frontend, case.std)
        assert verdict == "COMPATIBLE_WITH_RISK"
        assert "func_noexcept_removed" in kinds, frontend


_DEDUCED_RESULT = Case(
    _DEDUCES % "return a;" + _KEPT,
    _DEDUCES % _DOUBLE + _KEPT,
    "A<int> v; v.a = 3; v.b = 4; r = (int)v.get();",
    _INSTANTIATED,
    _INSTANTIATED,
)


@pytest.mark.known_gap_canary
def test_canary_a_deduced_result_of_an_extern_instance(tmp_path: Path) -> None:
    _build_sides(tmp_path, _DEDUCED_RESULT)
    assert _required(tmp_path, _DEDUCED_RESULT) == "BREAKING"
    verdict, kinds = _verdict(tmp_path, "castxml", _DEDUCED_RESULT.std)
    assert verdict == "COMPATIBLE_WITH_RISK"
    assert "template_body_changed" in kinds
