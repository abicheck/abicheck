"""Independent requirements on one explicit-object lambda call template."""

from __future__ import annotations

ALIAS = "api::Callback"
KEY = f"lambda {ALIAS}"
SIBLING_KEY = "lambda api::Independent"
OTHER_KEY = "lambda untouched::Callback"
HEADS = ("lambda-declarator", "requires-clause", "type-constraint")
CONCEPTS = ("HasA", "HasB")
State = tuple[int, bool]


def requirements(mask: int, names: tuple[str, ...] = CONCEPTS) -> tuple[str, ...]:
    return tuple(name for bit, name in enumerate(names) if mask & (1 << bit))


def header(state: State) -> str:
    mask, trailing = state
    parameter = "Receiver" if trailing else "Self"
    predicates = " && ".join(f"{name}<{parameter}>" for name in requirements(mask))
    return header_with_declarator(
        requires_declarator(
            (f"class {parameter}",), f"this {parameter}&&, int n", predicates, trailing
        )
    )


def requires_declarator(
    parameters: tuple[str, ...], arguments: str, predicates: str, trailing: bool
) -> str:
    clause = f" requires ({predicates})" if predicates else ""
    declarator = "<" + ", ".join(parameters) + ">"
    if not trailing:
        declarator += clause
    declarator += f"({arguments}) -> int"
    if trailing:
        declarator += clause
    return declarator


TYPE_CONSTRAINT_HEADERS = (
    "<HasA Self>(this Self&&, int n) -> int",
    "(this HasA auto&&, int n) -> int",
)


def type_constraint_header(index: int) -> str:
    return header_with_declarator(TYPE_CONSTRAINT_HEADERS[index])


def header_with_declarator(
    declarator: str,
    *,
    independent: str = "<class Self>(this Self&&, int n) -> int requires HasB<Self>",
    untouched: str = "<class Self>(this Self&&, int n) -> int",
    result: str = "n",
    extra_concepts: str = "",
) -> str:
    return (
        "namespace api {\n"
        "template<class T> concept HasA = requires { typename T::A; };\n"
        "template<class T> concept HasB = requires { typename T::B; };\n"
        f"{extra_concepts}"
        "struct Neither {};\n"
        "struct OnlyA { using A = int; };\n"
        "struct OnlyB { using B = int; };\n"
        "struct Both { using A = int; using B = int; };\n"
        f"using Callback = decltype([]{declarator} {{ return {result}; }});\n"
        f"using Independent = decltype([]{independent} {{ return {result}; }});\n"
        "}\n"
        "namespace untouched {\n"
        f"using Callback = decltype([]{untouched} {{ return {result}; }});\n"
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


def two_parameter_header(state: State) -> str:
    mask, trailing = state
    receiver, argument = ("Receiver", "Argument") if trailing else ("Self", "Arg")
    roles = requirements(mask, (receiver, argument))
    predicates = " && ".join(f"HasA<{role}>" for role in roles)
    return _two_parameter_header(
        requires_declarator(
            (f"class {receiver}", f"class {argument}"),
            f"this {receiver}&&, {argument}&&",
            predicates,
            trailing,
        )
    )


def two_parameter_type_constraint_header(mask: int, abbreviated: bool) -> str:
    receiver_constraint = "HasA " if mask & 1 else ""
    argument_constraint = "HasA " if mask & 2 else ""
    if abbreviated:
        return _two_parameter_header(
            f"(this {receiver_constraint}auto&&, {argument_constraint}auto&&) -> int"
        )
    receiver_template = receiver_constraint or "class "
    argument_template = argument_constraint or "class "
    return _two_parameter_header(
        f"<{receiver_template}Self, {argument_template}Arg>(this Self&&, Arg&&) -> int"
    )


def _two_parameter_header(declarator: str) -> str:
    return header_with_declarator(
        declarator,
        independent="<class Self, class Arg>(this Self&&, Arg&&) -> int requires HasA<Arg>",
        untouched="<class Self, class Arg>(this Self&&, Arg&&) -> int",
        result="0",
    )


TWO_PARAMETER_PREAMBLE = """\
#include "api.hpp"
#include <concepts>
template<class C, class S, class A> concept HasAddress = requires {
    { &C::template operator()<S, A> } -> std::same_as<int (*)(S&&, A&&)>;
};
"""
TWO_PARAMETER_CLIENTS = tuple(
    f"static_assert(HasAddress<api::Callback, api::{receiver}, api::{argument}>);"
    for receiver, argument in (
        ("Neither", "Neither"),
        ("OnlyA", "Neither"),
        ("Neither", "OnlyA"),
        ("OnlyA", "OnlyA"),
    )
)


MIXED_CONCEPTS = ("HasA", "Enabled")


def mixed_parameter_header(state: State) -> str:
    mask, trailing = state
    receiver, choice = ("Receiver", "Choice") if trailing else ("Self", "N")
    predicates = " && ".join(
        requirements(mask, (f"HasA<{receiver}>", f"Enabled<{choice}>"))
    )
    return _mixed_parameter_header(
        requires_declarator(
            (f"class {receiver}", f"int {choice}"),
            f"this {receiver}&&, int n",
            predicates,
            trailing,
        )
    )


def mixed_type_constraint_header(value_required: bool) -> str:
    clause = " requires Enabled<N>" if value_required else ""
    return _mixed_parameter_header(
        f"<HasA Self, int N>(this Self&&, int n) -> int{clause}"
    )


def mixed_literal_header(literal: int) -> str:
    return _mixed_parameter_header(
        f"<class Self, int N>(this Self&&, int n) -> int requires Enabled<N, {literal}>"
    )


def _mixed_parameter_header(declarator: str) -> str:
    return header_with_declarator(
        declarator,
        independent="<class Self, int N>(this Self&&, int n) -> int requires Enabled<N>",
        untouched="<class Self, int N>(this Self&&, int n) -> int",
        extra_concepts="template<int Value, int Expected = 1> concept Enabled = Value == Expected;\n",
    )


MIXED_PARAMETER_PREAMBLE = """\
#include "api.hpp"
#include <concepts>
template<class C, class S, int N> concept HasAddress = requires {
    { &C::template operator()<S, N> } -> std::same_as<int (*)(S&&, int)>;
};
"""
MIXED_PARAMETER_CLIENTS = tuple(
    f"static_assert(HasAddress<api::Callback, api::{receiver}, {value}>);"
    for receiver, value in (("Neither", 0), ("OnlyA", 0), ("Neither", 1), ("OnlyA", 1))
)
