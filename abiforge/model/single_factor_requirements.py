"""C++20 grammar witnesses for constraint expressions and requirements."""

from __future__ import annotations

from .single_factor_edits import HeaderEdit


def _concept_edit(
    rule: str, open_types: str, before: str, after: str
) -> tuple[HeaderEdit, str]:
    prefix = open_types + " template<class T> concept Public = "
    return (
        HeaderEdit(
            rule + "-client",
            rule,
            prefix + before + ";",
            prefix + after + ";",
            'static_assert(Public<First>, "first contract");',
            since=2020,
        ),
        'static_assert(Public<Second>, "replacement contract");',
    )


_EXACT = (
    (
        HeaderEdit(
            "constrained-placeholder-replaced",
            "placeholder-type-specifier",
            "template<class T> concept Single = (sizeof(T) == 1); "
            "template<class T> concept Pair = (sizeof(T) == 2); "
            "void accept(Single auto const&);",
            "template<class T> concept Single = (sizeof(T) == 1); "
            "template<class T> concept Pair = (sizeof(T) == 2); "
            "void accept(Pair auto const&);",
            "void client(char& value) { accept(value); }",
            since=2020,
        ),
        "void client(char (&value)[2]) { accept(value); }",
    ),
    _concept_edit(
        "requires-expression",
        "struct First { void read(); }; struct Second { void write(); };",
        "requires(T t) { t.read(); }",
        "requires(T t) { t.write(); }",
    ),
    _concept_edit(
        "requirement-parameter-list",
        "struct First { static void check(First*); static void check(const First*) = delete; }; "
        "struct Second { static void check(Second*) = delete; static void check(const Second*); };",
        "requires(T* t) { T::check(t); }",
        "requires(const T* t) { T::check(t); }",
    ),
    _concept_edit(
        "simple-requirement",
        "struct First { int operator[](int); }; struct Second { int operator()(int); };",
        "requires(T t) { t[0]; }",
        "requires(T t) { t(0); }",
    ),
    _concept_edit(
        "type-requirement",
        "struct First { using Input = int; }; struct Second { using Output = int; };",
        "requires { typename T::Input; }",
        "requires { typename T::Output; }",
    ),
    _concept_edit(
        "compound-requirement",
        "struct First { int read() noexcept; int write(); }; "
        "struct Second { int read(); int write() noexcept; };",
        "requires(T t) { { t.read() } noexcept; }",
        "requires(T t) { { t.write() } noexcept; }",
    ),
    _concept_edit(
        "return-type-requirement",
        "template<class L, class R> concept Same = __is_same(L, R); "
        "struct First { int read(); }; struct Second { double read(); };",
        "requires(T t) { { t.read() } -> Same<int>; }",
        "requires(T t) { { t.read() } -> Same<double>; }",
    ),
    _concept_edit(
        "nested-requirement",
        "struct First { static constexpr bool before = true, after = false; }; "
        "struct Second { static constexpr bool before = false, after = true; };",
        "requires { requires T::before; }",
        "requires { requires T::after; }",
    ),
    _concept_edit(
        "requirement-seq",
        "struct First { void keep(); void read(); }; "
        "struct Second { void keep(); void write(); };",
        "requires(T t) { t.keep(); t.read(); }",
        "requires(T t) { t.keep(); t.write(); }",
    ),
    _concept_edit(
        "requirement-body",
        "struct First { using Input = int; }; struct Second { using Output = int; };",
        "requires { typename T::Input; requires sizeof(typename T::Input) > 0; }",
        "requires { typename T::Output; requires sizeof(typename T::Output) > 0; }",
    ),
    _concept_edit(
        "requirement",
        "struct First { using Token = int; }; "
        "struct Second { static constexpr bool enabled = true; };",
        "requires { typename T::Token; }",
        "requires { requires T::enabled; }",
    ),
    _concept_edit(
        "constraint-expression",
        "using First = char; using Second = char[2];",
        "(sizeof(T) == 1)",
        "(sizeof(T) > 1)",
    ),
    (
        HeaderEdit(
            "concept-name-renamed",
            "concept-name",
            "template<class T> concept Public = true;",
            "template<class T> concept Replacement = true;",
            'static_assert(Public<int>, "old name");',
            since=2020,
        ),
        'static_assert(Replacement<int>, "replacement name");',
    ),
)

# The ordinary Forge client is the strict one. It compiles with the old
# header and is rejected by the tightened header. The other client accepts both.
_MONOTONE = (
    (
        HeaderEdit(
            "constraint-conjunction-tightened",
            "constraint-logical-and-expression",
            "template<class T> concept Public = (sizeof(T) > 0);",
            "template<class T> concept Public = (sizeof(T) > 0) && (sizeof(T) > 1);",
            'static_assert(Public<char>, "only accepted when relaxed");',
            since=2020,
        ),
        'static_assert(Public<char[2]>, "common client");',
    ),
    (
        HeaderEdit(
            "constraint-disjunction-tightened",
            "constraint-logical-or-expression",
            "template<class T> concept Public = (sizeof(T) == 1) || (sizeof(T) == 2) || (sizeof(T) == 3);",
            "template<class T> concept Public = (sizeof(T) == 1) || (sizeof(T) == 2);",
            'static_assert(Public<char[3]>, "only accepted when relaxed");',
            since=2020,
        ),
        'static_assert(Public<char[2]>, "common client");',
    ),
    (
        HeaderEdit(
            "alias-template-head-tightened",
            "template-head",
            "template<class T> using Public = T*;",
            "template<class T> requires (sizeof(T) > 1) using Public = T*;",
            "Public<char> client;",
            since=2020,
        ),
        "Public<char[2]> client;",
    ),
    (
        HeaderEdit(
            "variable-template-type-constraint-tightened",
            "type-constraint",
            "template<class T> concept Enabled = (sizeof(T) > 1); "
            "template<class T> inline constexpr int public_value = sizeof(T);",
            "template<class T> concept Enabled = (sizeof(T) > 1); "
            "template<Enabled T> inline constexpr int public_value = sizeof(T);",
            'static_assert(public_value<char> == 1, "only accepted when relaxed");',
            since=2020,
        ),
        'static_assert(public_value<char[2]> == 2, "common client");',
    ),
)

REQUIREMENT_HEADERS = tuple(edit for edit, _ in _EXACT + _MONOTONE)
REQUIREMENT_CLIENTS = {edit.name: client for edit, client in _EXACT + _MONOTONE}
MONOTONE_CLIENT_EDITS = frozenset(edit.name for edit, _ in _MONOTONE)
