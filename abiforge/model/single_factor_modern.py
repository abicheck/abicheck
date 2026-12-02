"""Client witnesses for grammar heads introduced after C++11."""

from .single_factor_edits import HeaderEdit
from .single_factor_preprocessing import (
    MODERN_PREPROCESSOR_CLIENTS,
    MODERN_PREPROCESSOR_HEADERS,
    MONOTONE_PREPROCESSOR_EDITS,
)
from .single_factor_requirements import (
    MONOTONE_CLIENT_EDITS as MONOTONE_REQUIREMENT_EDITS,
    REQUIREMENT_CLIENTS,
    REQUIREMENT_HEADERS,
)

# The C++14 grammar adds binary literals and distinguishes the two capture
# forms. Keep each witness tied to a single edit in the public header.
CXX14_HEADERS = (
    HeaderEdit(
        "binary-digit-value",
        "binary-digit",
        "enum BinaryDigit { digit = 0b1 };",
        "enum BinaryDigit { digit = 0b0 };",
        'static_assert(digit == 1, "digit");',
        since=2014,
    ),
    HeaderEdit(
        "binary-literal-value",
        "binary-literal",
        "enum BinaryLiteral { value = 0b1010 };",
        "enum BinaryLiteral { value = 0b1100 };",
        'static_assert(value == 10, "literal");',
        since=2014,
    ),
    HeaderEdit(
        "lambda-init-capture-type",
        "init-capture",
        "inline auto factory() { return [value = 1] { return value; }; }",
        "inline auto factory() { return [value = nullptr] { return value; }; }",
        "int old_client() { return factory()(); }",
        since=2014,
    ),
    HeaderEdit(
        "lambda-simple-capture-mode",
        "simple-capture",
        "inline auto factory(int& value) { "
        "return [value]() -> decltype(auto) { return (value); }; }",
        "inline auto factory(int& value) { "
        "return [&value]() -> decltype(auto) { return (value); }; }",
        "static_assert(__is_same(decltype(factory(*static_cast<int*>(nullptr))()), "
        'const int&), "capture by copy exposes const");',
        since=2014,
    ),
)


_FOLD = "template<class... T> constexpr int fold(T... values) { return %s; }"
_BASES = "struct A { void f(); }; struct B { void g(); }; "

CXX17_HEADERS = (
    HeaderEdit(
        "fold-initial-value",
        "fold-expression",
        _FOLD % "(0 + ... + values)",
        _FOLD % "(2 + ... + values)",
        'static_assert(fold() == 0 && fold(1, 3) == 4, "fold identity");',
        since=2017,
    ),
    HeaderEdit(
        "fold-operator-choice",
        "fold-operator",
        _FOLD % "(0 + ... + values)",
        _FOLD % "(0 | ... | values)",
        'static_assert(fold(1, 3) == 4, "fold sums");',
        since=2017,
    ),
    HeaderEdit(
        "if-initializer-type",
        "init-statement",
        "#define API_IF if (auto count = 0; count == 0)",
        "#define API_IF if (auto count = 0u; count == 0)",
        'void old_client() { API_IF { static_assert(__is_same(decltype(count), int), "signed"); } }',
        since=2017,
    ),
    HeaderEdit(
        "nested-namespace-relocated",
        "nested-namespace-definition",
        "namespace outer::inner { struct Public {}; }",
        "namespace outer::other { struct Public {}; }",
        "outer::inner::Public old_client;",
        since=2017,
    ),
    HeaderEdit(
        "namespace-outer-scope",
        "enclosing-namespace-specifier",
        "namespace outer::before::stable { enum { size = 2 }; }",
        "namespace outer::after::stable { enum { size = 2 }; }",
        "int old_client[outer::before::stable::size];",
        since=2017,
    ),
    HeaderEdit(
        "using-declarator-target",
        "using-declarator",
        "namespace a { extern int value; } namespace b { extern long value; } "
        "namespace api { using a::value; }",
        "namespace a { extern int value; } namespace b { extern long value; } "
        "namespace api { using b::value; }",
        "int* old_client = &api::value;",
        since=2017,
    ),
    HeaderEdit(
        "using-declarator-list-shortened",
        "using-declarator-list",
        _BASES + "struct D : A, B { using A::f, B::g; void g(int); };",
        _BASES + "struct D : A, B { using A::f; void g(int); };",
        "void old_client(D& d) { d.g(); }",
        since=2017,
    ),
    HeaderEdit(
        "has-include-public-type",
        "has-include-expression",
        '#if __has_include("opt.hpp")\nstruct Optional {};\n#endif',
        '#if __has_include("missing.hpp")\nstruct Optional {};\n#endif',
        "Optional old_client;",
        since=2017,
        include_files=(("opt.hpp", ""),),
    ),
)


# One independently specified client for the replacement. Each pair of
# clients discriminates the two header states in both directions.
REPLACEMENT_CLIENTS = {
    "binary-digit-value": 'static_assert(digit == 0, "digit");',
    "binary-literal-value": 'static_assert(value == 12, "literal");',
    "lambda-init-capture-type": "decltype(nullptr) client() { return factory()(); }",
    "lambda-simple-capture-mode": (
        "static_assert(__is_same(decltype(factory(*static_cast<int*>(nullptr))()), "
        'int&), "capture by reference retains mutability");'
    ),
    "fold-initial-value": 'static_assert(fold() == 2 && fold(1, 3) == 6, "fold identity");',
    "fold-operator-choice": 'static_assert(fold(1, 3) == 3, "fold bitwise union");',
    "if-initializer-type": (
        'void client() { API_IF { static_assert(__is_same(decltype(count), unsigned int), "unsigned"); } }'
    ),
    "nested-namespace-relocated": "outer::other::Public client;",
    "namespace-outer-scope": "int client[outer::after::stable::size];",
    "using-declarator-target": "long* client = &api::value;",
    "using-declarator-list-shortened": "auto client = &D::g;",
    "has-include-public-type": "struct Optional {};",
}


def _literal_comparison(
    name, grammar, before, after, old, new, *, since=2017, through=None
):
    return (
        HeaderEdit(
            name,
            grammar,
            f"enum Literal {{ observed = static_cast<int>({before}) }};",
            f"enum Literal {{ observed = static_cast<int>({after}) }};",
            f'static_assert(observed == {old}, "old numerical value");',
            since=since,
            through=through,
        ),
        f'static_assert(observed == {new}, "replacement numerical value");',
    )


_TYPE_CHECK = 'static_assert(__is_same(Value, %s), "declared type");'


def _alias_comparison(name, grammar, before, after):
    return (
        HeaderEdit(
            name,
            grammar,
            f"using Value = {before};",
            f"using Value = {after};",
            _TYPE_CHECK % before,
            since=2017,
        ),
        _TYPE_CHECK % after,
    )


_PREPROCESSOR_TYPES = "\nstruct Optional {};\n#else\nstruct Alternative {};\n#endif"


def _preprocessor_comparison(name, grammar, before, after, includes=()):
    return (
        HeaderEdit(
            name,
            grammar,
            before + _PREPROCESSOR_TYPES,
            after + _PREPROCESSOR_TYPES,
            "Optional old_client;",
            since=2017,
            include_files=includes,
        ),
        "Alternative client;",
    )


_CXX17_EXTRA = (
    _literal_comparison(
        "binary-exponent-value", "binary-exponent-part", "0x1p1", "0x1p2", 2, 4
    ),
    _literal_comparison(
        "decimal-floating-value",
        "decimal-floating-literal",
        "1.0",
        "2.0",
        1,
        2,
        through=2017,
    ),
    _literal_comparison(
        "hex-float-value",
        "hexadecimal-floating-literal",
        "0x1.8p2",
        "0x1.8p3",
        6,
        12,
        through=2017,
    ),
    _literal_comparison(
        "hex-digits-value", "hexadecimal-digit-sequence", "0x1Ap0", "0x2Ap0", 26, 42
    ),
    _literal_comparison(
        "hex-fraction-value",
        "hexadecimal-fractional-constant",
        "0x1.8p1",
        "0x1.0p1",
        3,
        2,
    ),
    _alias_comparison("defining-type-id-binding", "defining-type-id", "int", "long"),
    _alias_comparison(
        "defining-type-sequence",
        "defining-type-specifier-seq",
        "unsigned int",
        "unsigned long",
    ),
    _preprocessor_comparison(
        "defined-macro-name",
        "defined-macro-expression",
        "#define HAS_FEATURE\n#if defined(HAS_FEATURE)",
        "#define HAS_FEATURE\n#if defined(MISSING_FEATURE)",
    ),
    _preprocessor_comparison(
        "angled-include-tokens",
        "h-pp-tokens",
        "#if __has_include(<present.hpp>)",
        "#if __has_include(<missing.hpp>)",
        (("present.hpp", ""),),
    ),
    _preprocessor_comparison(
        "angled-include-punctuator",
        "h-preprocessing-token",
        "#if __has_include(<api-opt.hpp>)",
        "#if __has_include(<api+opt.hpp>)",
        (("api-opt.hpp", ""),),
    ),
    (
        HeaderEdit(
            "defining-type-specifier-member",
            "defining-type-specifier",
            "using Value = struct Record { int member; };",
            "using Value = struct Record { long member; };",
            'static_assert(__is_same(decltype(Value::member), int), "member type");',
            since=2017,
        ),
        'static_assert(__is_same(decltype(Value::member), long), "member type");',
    ),
    (
        HeaderEdit(
            "enum-head-name-changed",
            "enum-head-name",
            "enum class Before { zero };",
            "enum class After { zero };",
            "Before client = Before::zero;",
            since=2017,
        ),
        "After client = After::zero;",
    ),
    (
        HeaderEdit(
            "braced-return-value",
            "expr-or-braced-init-list",
            "constexpr int value() { return {1}; }",
            "constexpr int value() { return 2; }",
            'static_assert(value() == 1, "one");',
            since=2017,
        ),
        'static_assert(value() == 2, "two");',
    ),
    (
        HeaderEdit(
            "constructor-parameter-without-declspec",
            "nodeclspec-function-declaration",
            "struct Value { Value(int); };",
            "struct Value { Value(int*); };",
            "Value client(7);",
            since=2017,
        ),
        "Value client(nullptr);",
    ),
)

CXX17_CONTROLS = (
    HeaderEdit(
        "attribute-namespace-spelling",
        "attribute-using-prefix",
        "struct [[using gnu: aligned(8)]] Value { char v; };",
        "struct [[gnu::aligned(8)]] Value { char v; };",
        'static_assert(alignof(Value) == 8, "alignment");',
        compatible=True,
        since=2017,
    ),
    HeaderEdit(
        "hex-float-prefix-case",
        "hexadecimal-prefix",
        "enum Literal { observed = static_cast<int>(0x1p1) };",
        "enum Literal { observed = static_cast<int>(0X1p1) };",
        'static_assert(observed == 2, "numerical value");',
        compatible=True,
        since=2017,
    ),
    HeaderEdit(
        "template-type-parameter-keyword",
        "type-parameter-key",
        "template<template<class> class T> using Value = T<int>;",
        "template<template<class> typename T> using Value = T<int>;",
        "template<class T> struct Box {}; "
        'static_assert(__is_same(Value<Box>, Box<int>), "template argument");',
        compatible=True,
        since=2017,
    ),
)

CXX17_HEADERS += tuple(edit for edit, _ in _CXX17_EXTRA) + CXX17_CONTROLS
REPLACEMENT_CLIENTS.update({edit.name: client for edit, client in _CXX17_EXTRA})

_CXX20_LITERALS = (
    _literal_comparison(
        "decimal-floating-point-value",
        "decimal-floating-point-literal",
        "1.0",
        "2.0",
        1,
        2,
        since=2020,
    ),
    _literal_comparison(
        "hex-floating-point-value",
        "hexadecimal-floating-point-literal",
        "0x1.8p2",
        "0x1.8p3",
        6,
        12,
        since=2020,
    ),
)
CXX20_HEADERS = (
    tuple(edit for edit, _ in _CXX20_LITERALS)
    + REQUIREMENT_HEADERS
    + MODERN_PREPROCESSOR_HEADERS
)
REPLACEMENT_CLIENTS.update({edit.name: client for edit, client in _CXX20_LITERALS})
REPLACEMENT_CLIENTS.update(REQUIREMENT_CLIENTS)
REPLACEMENT_CLIENTS.update(MODERN_PREPROCESSOR_CLIENTS)
MONOTONE_CLIENT_EDITS = MONOTONE_REQUIREMENT_EDITS | MONOTONE_PREPROCESSOR_EDITS
MODERN_HEADERS = CXX14_HEADERS + CXX17_HEADERS + CXX20_HEADERS
