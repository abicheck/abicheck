"""Independent requirements on one explicit-object lambda call template."""

from __future__ import annotations

ALIAS = "api::Callback"
KEY = f"lambda {ALIAS}"
SIBLING_KEY = "lambda api::Independent"
OTHER_KEY = "lambda untouched::Callback"
HEADS = ("lambda-declarator", "requires-clause", "type-constraint")
CONCEPTS = ("HasA", "HasB")
State = tuple[int, bool]


def requirements(mask: int) -> tuple[str, ...]:
    return tuple(name for bit, name in enumerate(CONCEPTS) if mask & (1 << bit))


def header(state: State) -> str:
    mask, trailing = state
    parameter = "Receiver" if trailing else "Self"
    predicates = " && ".join(f"{name}<{parameter}>" for name in requirements(mask))
    clause = f" requires ({predicates})" if predicates else ""
    declarator = f"<class {parameter}>"
    if not trailing:
        declarator += clause
    declarator += f"(this {parameter}&&, int n) -> int"
    if trailing:
        declarator += clause
    return _header(declarator)


TYPE_CONSTRAINT_HEADERS = (
    "<HasA Self>(this Self&&, int n) -> int",
    "(this HasA auto&&, int n) -> int",
)


def type_constraint_header(index: int) -> str:
    return _header(TYPE_CONSTRAINT_HEADERS[index])


def _header(declarator: str) -> str:
    return (
        "namespace api {\n"
        "template<class T> concept HasA = requires { typename T::A; };\n"
        "template<class T> concept HasB = requires { typename T::B; };\n"
        "struct Neither {};\n"
        "struct OnlyA { using A = int; };\n"
        "struct OnlyB { using B = int; };\n"
        "struct Both { using A = int; using B = int; };\n"
        f"using Callback = decltype([]{declarator} {{ return n; }});\n"
        "using Independent = decltype([]<class Self>(this Self&&, int n) -> int\n"
        "    requires HasB<Self> { return n; });\n"
        "}\n"
        "namespace untouched {\n"
        "using Callback = decltype([]<class Self>(this Self&&, int n) -> int { return n; });\n"
        "}\n"
        'extern "C" int anchor();\n'
    )


CLIENT_PREAMBLE = """\
#include "api.hpp"
#include <concepts>
template<class C, class T> concept HasAddress = requires {
    { &C::template operator()<T> } -> std::same_as<int (*)(T&&, int)>;
};
"""
CLIENTS = tuple(
    f"static_assert(HasAddress<api::Callback, api::{receiver}>);"
    for receiver in ("Neither", "OnlyA", "OnlyB", "Both")
)


def accepts(mask: int, client: int) -> bool:
    return (mask & client) == mask
