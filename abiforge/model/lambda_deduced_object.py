"""Concrete and forwarding object parameters on direct C++23 lambda aliases."""

from __future__ import annotations

from .lambda_explicit_object import ALIAS as ALIAS, HEADS as HEADS, POINTER_FORMS

State = tuple[bool, bool]
KINDS = ("explicit_object", "deduced_explicit_object")
CONST_LVALUE_KIND = "const_lvalue_explicit_object"
CONST_LVALUE_FORM = "function template with const lvalue explicit object parameter"
DECLARATION_FORMS = (
    POINTER_FORMS[2],
    "function template with deduced explicit object parameter",
)
CLIENTS = (
    "int use() { return anchor(); }",
    "static_assert(HasConcrete<api::Callback>);",
    "static_assert(HasLvalue<api::Callback>);",
    "static_assert(HasRvalue<api::Callback>);",
)
CLIENT_PREAMBLE = """#include "api.hpp"
#include <concepts>
template<class C> concept HasConcrete = requires {
    { &C::operator() } -> std::same_as<int (*)(const api::Receiver&, int)>;
};
template<class C> concept HasLvalue = requires {
    { &C::template operator()<api::Receiver&> } -> std::same_as<int (*)(api::Receiver&, int)>;
};
template<class C> concept HasRvalue = requires {
    { &C::template operator()<api::Receiver> } -> std::same_as<int (*)(api::Receiver&&, int)>;
};
"""
_DECLARATORS = (
    ("(this const Receiver& self, int n)", "(this Receiver const &self, int n)"),
    ("(this auto&& self, int n)", "<class Self>(this Self&& self, int n)"),
)
_CONST_DECLARATORS = (
    "(this auto const& self, int n)",
    "<class Self>(this Self const& self, int n)",
)


def header(state: State, *, const_receiver: bool = False) -> str:
    deduced, alternate = state
    declarator = (
        _CONST_DECLARATORS[alternate]
        if const_receiver
        else _DECLARATORS[deduced][alternate]
    )
    return header_with_declarator(declarator)


def header_with_declarator(declarator: str) -> str:
    return (
        "namespace api {\n"
        "struct Receiver {};\n"
        f"using Callback = decltype([]{declarator} {{ return n + 1; }});\n"
        "}\n"
        "namespace unchanged { using Callback = decltype([](int n) { return n + 1; }); }\n"
        "namespace other {\n"
        "using Callback = decltype([](this const api::Receiver&, auto n) { return n; });\n"
        "}\n"
        'extern "C" int anchor();\n'
    )


def accepts(deduced: bool, client: int) -> bool:
    return client == 0 or (client >= 2) == deduced
