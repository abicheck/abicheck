# SPDX-License-Identifier: Apache-2.0
"""What a caller may write about a template, judged against the compiler.

The harness is ``tests/test_source_names_integration.py``'s: a break is a
client that compiles against the old header and not against the new one, a
control compiles against both and must stay quiet. No library export changes in
any case, so only the headers can tell the two apart.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests import test_source_names_integration as harness
from tests.test_source_names_integration import Case

pytestmark = [pytest.mark.integration, *harness.pytestmark]


_TT = "#include <type_traits>\n"
_ENABLED = (
    _TT
    + "template <class T, std::enable_if_t<%s, int> = 0> T same(T x) { return x; }\n"
)
_OLD_STYLE = (
    _TT
    + "template <class T, class = typename std::enable_if<%s>::type>\n"
    + "T zork(T x) { return x; }\n"
)

CASES = {
    # -- the head of a function template
    "function_gains_undeducible": Case(
        "template <class T> T as(int);",
        "template <class T, class U> T as(int);",
        "char c() { return as<char>(1); }",
        "mandatory_template_param_added",
    ),
    "member_function_gains_undeducible": Case(
        "struct S { template <class T> T as(); };",
        "struct S { template <class T, class U> T as(); };",
        "char c(S &s) { return s.as<char>(); }",
        "mandatory_template_param_added",
    ),
    "function_value_type_narrowed": Case(
        "template <unsigned N> int sz() { return 0; }",
        "template <signed char N> int sz() { return 0; }",
        "int c() { return sz<300>(); }",
        "template_parameter_list_changed",
    ),
    "function_type_to_value": Case(
        "template <class T> int k() { return 0; }",
        "template <int N> int k() { return 0; }",
        "int c() { return k<char>(); }",
        "template_parameter_list_changed",
    ),
    "function_gains_enable_if": Case(
        "template <class T> T same(T x) { return x; }",
        _ENABLED % "std::is_integral<T>::value",
        "double c() { return same(1.5); }",
        "template_parameter_list_changed",
    ),
    "function_tightens_enable_if": Case(
        _ENABLED % "std::is_arithmetic<T>::value",
        _ENABLED % "std::is_integral<T>::value",
        "double c() { return same(1.5); }",
        "template_parameter_list_changed",
    ),
    "function_tightens_defaulted_type": Case(
        _OLD_STYLE % "std::is_arithmetic<T>::value",
        _OLD_STYLE % "std::is_integral<T>::value",
        "double c() { return zork(1.5); }",
        "template_param_default_changed",
    ),
    "function_gains_defaulted": Case(
        "template <class T> T as(int);",
        "template <class T, class U = T> T as(int);",
        "char c() { return as<char>(1); }",
        None,
    ),
    "function_gains_pack": Case(
        "template <class T> T as(int);",
        "template <class T, class... U> T as(int);",
        "char c() { return as<char>(1); }",
        None,
    ),
    "function_loosens_enable_if": Case(
        _ENABLED % "std::is_integral<T>::value",
        "template <class T> T same(T x) { return x; }",
        "int c() { return same(1); }",
        None,
    ),
    "function_respells_condition": Case(
        _ENABLED % "std::is_integral<T>::value",
        _ENABLED % "std::is_integral_v<T>",
        "int c() { return same(1); }",
        None,
    ),
    "function_renames_parameters": Case(
        "template <class T, int N> T as(int);",
        "template <class R, int Count> R as(int);",
        "char c() { return as<char, 2>(1); }",
        None,
    ),
    # -- the head of a class, alias and variable template
    "class_loses_parameter": Case(
        "template <class T, class U = int> struct Box { T v; };",
        "template <class T> struct Box { T v; };",
        "Box<int, char> c;",
        "template_parameter_list_changed",
    ),
    "class_type_to_value": Case(
        "template <class T> struct Tag { int v; };",
        "template <int N> struct Tag { int v; };",
        "Tag<char> c;",
        "template_parameter_list_changed",
    ),
    "class_value_type_narrowed": Case(
        "template <unsigned N> struct Buf { int v; };",
        "template <signed char N> struct Buf { int v; };",
        "Buf<300> c;",
        "template_parameter_list_changed",
    ),
    "class_loses_pack": Case(
        "template <class... T> struct Pk { int v; };",
        "template <class T> struct Pk { int v; };",
        "Pk<int, char> c;",
        "template_parameter_list_changed",
    ),
    "class_gains_pack": Case(
        "template <class T> struct Pk { int v; };",
        "template <class T, class... U> struct Pk { int v; };",
        "Pk<int> c;",
        None,
    ),
    "class_value_becomes_auto": Case(
        "template <int N> struct Buf { int v; };",
        "template <auto N> struct Buf { int v; };",
        "Buf<300> c;",
        None,
    ),
    "class_renames_parameters": Case(
        "template <class T, class U = int> struct B { T a; U b; };",
        "template <class X, class Y = int> struct B { X a; Y b; };",
        "B<int> c;",
        None,
    ),
    "alias_gains_parameter": Case(
        "template <class T> using P = T *;",
        "template <class T, class U> using P = T *;",
        "P<int> c;",
        "mandatory_template_param_added",
    ),
    "variable_gains_parameter": Case(
        "template <class T> constexpr int sz = sizeof(T);",
        "template <class T, class U> constexpr int sz = sizeof(T);",
        "int c = sz<int>;",
        "mandatory_template_param_added",
    ),
    "variable_gains_defaulted": Case(
        "template <class T> constexpr int sz = sizeof(T);",
        "template <class T, class U = int> constexpr int sz = sizeof(T);",
        "int c = sz<int>;",
        None,
    ),
    # -- the members of a class pattern
    "pattern_becomes_final": Case(
        "template <class T> struct Box { T v; };",
        "template <class T> struct Box final { T v; };",
        "struct D : Box<int> {};",
        "type_became_final",
    ),
    "pattern_becomes_abstract": Case(
        "template <class T> struct I { virtual ~I() {} };",
        "template <class T> struct I { virtual ~I() {} virtual void f(T) = 0; };",
        "struct D : I<int> {}; D c;",
        "type_became_abstract",
    ),
    "pattern_loses_static_data": Case(
        "template <class T> struct Box { static int cnt; static int n; };",
        "template <class T> struct Box { static int n; };",
        "int c() { return Box<int>::cnt; }",
        "var_removed",
    ),
    "pattern_loses_static_function": Case(
        "template <class T> struct Box { static int f() { return 1; } };",
        "template <class T> struct Box { int f() { return 1; } };",
        "int c() { return Box<int>::f(); }",
        "func_static_changed",
    ),
    "pattern_loses_enumerator": Case(
        "template <class T> struct Box { enum K { A, B }; };",
        "template <class T> struct Box { enum K { A }; };",
        "int c = Box<int>::B;",
        "enum_member_removed",
    ),
    "pattern_loses_nested_class": Case(
        "template <class T> struct Box { struct It { T *p; }; T v; };",
        "template <class T> struct Box { T v; };",
        "Box<int>::It c;",
        "type_removed",
    ),
    "pattern_loses_friend_operator": Case(
        "template <class T> struct Box { T v;\n"
        "friend bool operator==(const Box &a, const Box &b) { return a.v == b.v; } };",
        "template <class T> struct Box { T v; };",
        "bool c(Box<int> &a) { return a == a; }",
        "hidden_friend_removed",
    ),
    "pattern_constructor_explicit": Case(
        "template <class T> struct Box { Box(int) {} T v; };",
        "template <class T> struct Box { explicit Box(int) {} T v; };",
        "Box<int> c() { return 1; }",
        "ctor_explicit_added",
    ),
    "constructor_template_explicit": Case(
        "struct S { template <class T> S(T) {} };",
        "struct S { template <class T> explicit S(T) {} };",
        "S c() { return 1; }",
        "ctor_explicit_added",
    ),
    "partial_specialization_removed": Case(
        "template <class T> struct Fn;\n"
        "template <class R, class A> struct Fn<R(A)> { R *p; };",
        "template <class T> struct Fn;",
        "Fn<int(char)> c;",
        "type_removed",
    ),
    # -- a class that was an aggregate
    "aggregate_gains_default_constructor": Case(
        "struct W { int a, b; };",
        "struct W { W() {} int a, b; };",
        "W c{1, 2};",
        "aggregate_initialization_lost",
    ),
    "aggregate_gains_other_constructor": Case(
        "namespace n { struct W { int a, b; }; }",
        "namespace n { struct W { W(const char *) {} int a, b; }; }",
        "n::W c{1, 2};",
        "aggregate_initialization_lost",
    ),
    "aggregate_declares_defaulted_constructor": Case(
        "struct W { int a, b; };",
        "struct W { W() = default; int a, b; };",
        "W c{1, 2};",
        None,
    ),
    "private_nested_aggregate_gains_constructor": Case(
        "struct W { int a; private: struct In { int a, b; }; };",
        "struct W { int a; private: struct In { In(const char *); int a, b; }; };",
        "W *c;",
        None,
    ),
    "aggregate_gains_function": Case(
        "struct W { int a, b; };",
        "struct W { int a, b; int sum() const { return a + b; } };",
        "W c{1, 2};",
        None,
    ),
}

CONTRACT_KINDS = {
    "template_parameter_list_changed",
    "mandatory_template_param_added",
    "aggregate_initialization_lost",
} | {case.kind for case in CASES.values() if case.kind}


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("name", list(CASES))
def test_template_contract_follows_the_compiler(
    tmp_path: Path, name: str, frontend: str
) -> None:
    case = CASES[name]
    assert harness._compiles(tmp_path / "old", case.old, case.client)
    assert harness._compiles(tmp_path / "new", case.new, case.client) is (
        case.kind is None
    )
    for side in ("old", "new"):
        harness.build(tmp_path / side, "int anchor() { return 1; }")

    found = harness.compare(tmp_path, frontend=frontend)

    if case.kind is None:
        assert not CONTRACT_KINDS & found.keys(), found
        assert "declaration_renamed" not in found
    else:
        assert case.kind in found


#: ``(old, new, kind)``: a pattern whose edit changes the layout of every
#: specialization a caller instantiates.
LAYOUTS = {
    "alignas": (
        "template <class T> struct Box { T v; };",
        "template <class T> struct alignas(32) Box { T v; };",
        "type_alignment_changed",
    ),
    "field_order": (
        "template <class T> struct Box { T v; char n; short m; int k; };",
        "template <class T> struct Box { T v; short m; char n; int k; char z; };",
        "type_field_added",
    ),
    "same_fields_reordered": (
        "template <class T> struct Box { char a; int b; char c; T v; };",
        "template <class T> struct Box { char a; char c; int b; T v; };",
        "type_field_offset_changed",
    ),
    "nested_class_field": (
        "template <class T> struct Box { struct It { T *p; }; It v; };",
        "template <class T> struct Box { struct It { T *p; T *e; }; It v; };",
        "type_field_added",
    ),
    # Named in a declaration only: clang lays the instance out and lists nothing.
    "class_of_a_declared_instance": (
        "typedef unsigned long long A;\n"
        "template <class T> struct Box { struct R { T v; A m; }; R r; };\n"
        "Box<char>::R *make();",
        "typedef unsigned long long A;\n"
        "template <class T> struct Box { struct R { T v; }; R r; };\n"
        "Box<char>::R *make();",
        "type_field_removed",
    ),
    # The specialization is laid out on its own and says nothing about ``Box``.
    "primary_beside_a_specialization": (
        "template <class T> struct Box { T v; };\n"
        "template <> struct Box<char> { int z; };",
        "template <class T> struct Box { T v; int n; };\n"
        "template <> struct Box<char> { int z; };",
        "type_field_added",
    ),
    "virtual_destructor": (
        "template <class T> struct Box { T v; ~Box() {} };",
        "template <class T> struct Box { T v; virtual ~Box() {} };",
        "type_vtable_changed",
    ),
}


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("name", list(LAYOUTS))
def test_an_uninstantiated_pattern_layout(
    tmp_path: Path, name: str, frontend: str
) -> None:
    """The oracle is what the compiler lays out for ``Box<int>``."""
    old, new, kind = LAYOUTS[name]
    probe = (
        '#include <cstddef>\n#include <cstdio>\n#include "api.h"\n'
        "struct P { char c; Box<int> b; };\nint main() {\n"
        'Box<int> *b = nullptr; (void)b; std::printf("%zu %zu %s\\n", '
        'sizeof(P), alignof(P), __is_polymorphic(Box<int>) ? "v" : "-"); }\n'
    )
    seen = {}
    for side, header in (("old", old), ("new", new)):
        assert harness._compiles(tmp_path / side, header, "")
        (tmp_path / side / "probe.cpp").write_text(probe)
        binary = tmp_path / side / "probe"
        subprocess.run(
            ["g++", "-w", "-std=c++17", str(tmp_path / side / "probe.cpp")]
            + ["-o", str(binary)],
            check=True,
        )
        seen[side] = subprocess.run(
            [str(binary)], capture_output=True, check=True
        ).stdout
        harness.build(tmp_path / side, "int anchor() { return 1; }")
    assert seen["old"] != seen["new"]

    assert kind in harness.compare(tmp_path, frontend=frontend)


_SMALL = (
    "template <class T, int N = %d> struct Small { T *p; unsigned char buf[N]; };\n"
)
_CAP = "constexpr int cap = %d;\n" + _SMALL.replace("%d", "cap")

#: ``(old, new, library, kinds one of which must report)`` for a use whose
#: *written* type stays ``Small<int>``.
COMPLETED = {
    "return": ("Small<int> *f();", "Small<int> *f() { return nullptr; }"),
    "by_value": ("Small<int> f();", "Small<int> f() { return {}; }"),
    "extern_c": (
        'extern "C" int f(Small<int> *);',
        "int f(Small<int> *) { return 0; }",
    ),
    "variable": ("extern Small<int> *f;", "Small<int> *f = nullptr;"),
}


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("template", [_SMALL, _CAP], ids=["literal", "constant"])
@pytest.mark.parametrize("use", list(COMPLETED))
def test_a_changed_default_changes_the_type_a_written_use_names(
    tmp_path: Path, use: str, template: str, frontend: str
) -> None:
    declaration, definition = COMPLETED[use]
    for side, count in (("old", 4), ("new", 8)):
        assert harness._compiles(
            tmp_path / side, template % count + declaration, "int n;"
        )
        harness.build(tmp_path / side, f"int anchor() {{ return 1; }}\n{definition}")

    found = harness.compare(tmp_path, frontend=frontend)

    assert found.keys() & {
        "func_return_changed",
        "func_params_changed",
        "var_type_changed",
        "type_size_changed",
        "type_field_type_changed",
    }, found


#: A use site writes another argument; no template parameter changed.
USES = {
    "own_variadic": (
        "template <class... T> struct Pk { int v; };\n"
        "inline int g() { Pk<%s> p; Pk<%s> q; p = q; return p.v; }",
        ("int, int", "int, int, int"),
    ),
    "own_value": (
        "template <class T, int N> struct Vec { T d[N]; };\n"
        "inline int g() { Vec<int, %s> a{}, b{}; a = b; return a.d[0]; }",
        ("4", "8"),
    ),
    "std_variant": (
        "#include <variant>\ninline int g() { std::variant<%s> v; return v.index(); }",
        ("int, char", "int, char, double"),
    ),
    "std_map": (
        "#include <functional>\n#include <map>\n"
        "inline int g() { std::map<%s> v; return v.size(); }",
        ("int, char", "int, char, std::greater<int>"),
    ),
}


@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize("name", list(USES))
def test_another_argument_is_no_statement_about_the_template(
    tmp_path: Path, name: str, frontend: str
) -> None:
    text, arguments = USES[name]
    for side, argument in zip(("old", "new"), arguments, strict=True):
        header = text.replace("%s", argument)
        assert harness._compiles(tmp_path / side, header, "int c() { return g(); }")
        harness.build(tmp_path / side, "int anchor() { return 1; }")

    found = harness.compare(tmp_path, frontend=frontend)

    assert not found.keys() & {
        "mandatory_template_param_added",
        "default_template_arg_changed",
        "template_parameter_list_changed",
    }, found


@pytest.mark.known_gap_canary
def test_castxml_misses_a_private_nested_class_of_a_pattern(tmp_path: Path) -> None:
    """Canary: the grown ``Box<int>`` reads ``NO_CHANGE`` with castxml only."""
    header = (
        "template <class T> struct Box { T get() { return i.a; }\n"
        "private: struct In { T a; %s }; In i; };"
    )
    for side, field in (("old", ""), ("new", "T b;")):
        assert harness._compiles(tmp_path / side, header % field, "Box<int> c;")
        harness.build(tmp_path / side, "int anchor() { return 1; }")

    assert "type_field_added" in {
        kind.replace("_compatible", "")
        for kind in harness.compare(tmp_path, frontend="clang")
    }
    assert harness.compare(tmp_path, frontend="castxml") == {}
