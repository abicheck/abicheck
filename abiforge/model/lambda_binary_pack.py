"""Logical binary folds with a Boolean initializer on explicit-object lambda aliases."""

from __future__ import annotations

from itertools import product

from .lambda_constraints import State, header_with_declarator, requires_declarator
from .lambda_pack_constraints import HEADS as HEADS, PACKS

FORMS = (("&&", "Seed"), ("&&", "!Seed"), ("||", "Seed"), ("||", "!Seed"))
VALUE_FORMS = tuple(
    (operator, seed, target) for operator, seed in FORMS for target in (0, 1)
)
CLIENT_ARGUMENTS = tuple(product(PACKS, (False, True)))


def _render(trailing: bool, constraint: str) -> str:
    return header_with_declarator(
        requires_declarator(
            ("class Receiver", "bool Seed", "class... Args"),
            "this Receiver&&, Args&&...",
            constraint,
            trailing,
        ),
        independent="<class Receiver, bool Seed, class... Args>"
        "(this Receiver&&, Args&&...) -> int requires (HasA<Args> || ... || Seed)",
        untouched="<class Receiver, bool Seed, class... Args>(this Receiver&&, Args&&...) -> int",
        result="0",
    )


def header(state: State, *, left: bool = False) -> str:
    form, trailing = state
    operator, seed = FORMS[form]
    first, last = (seed, "HasA<Args>") if left else ("HasA<Args>", seed)
    return _render(trailing, f"({first} {operator} ... {operator} {last})")


def one_edit(old: int, new: int) -> bool:
    return (old ^ new) in (0, 1, 2, 4)


def value_header(state: State) -> str:
    form, trailing = state
    operator, seed, target = VALUE_FORMS[form]
    if trailing:
        seed = "((!(Seed)))" if seed == "!Seed" else "((Seed))"
    declarations = ("class Receiver", "bool Seed", "int... Values")
    arguments = "this Receiver&&, int n"
    return header_with_declarator(
        requires_declarator(
            declarations,
            arguments,
            f"(Enabled<Values, {target}> {operator} ... {operator} {seed})",
            trailing,
        ),
        independent="<class Receiver, bool Seed, int... Values>"
        "(this Receiver&&, int n) -> int requires (Enabled<Values, 1> || ... || Seed)",
        untouched="<class Receiver, bool Seed, int... Values>(this Receiver&&, int n) -> int",
        extra_concepts="template<int Value, int Expected> concept Enabled = Value == Expected;\n",
    )


def literal_header(operator: str, seed: bool | None) -> str:
    fold = (
        f"(HasA<Args> {operator} ...)"
        if seed is None
        else f"(HasA<Args> {operator} ... {operator} {str(seed).lower()})"
    )
    # The receiver escape keeps even an absorbing false conjunction satisfiable.
    return _render(True, f"HasB<Receiver> || {fold}")


CLIENT_PREAMBLE = """\
#include "api.hpp"
#include <concepts>
template<class C, class R, bool Seed, class... A> concept HasAddress = requires {
    { &C::template operator()<R, Seed, A...> } -> std::same_as<int (*)(R&&, A&&...)>;
};
"""
ESCAPE_CLIENT = "static_assert(HasAddress<api::Callback, api::OnlyB, false>);"


def _client(pack: tuple[bool, ...], seed: bool) -> str:
    arguments = "".join(
        ", api::OnlyA" if marked else ", api::Neither" for marked in pack
    )
    return f"static_assert(HasAddress<api::Callback, api::Neither, {str(seed).lower()}{arguments}>);"


CLIENTS = tuple(_client(pack, seed) for pack, seed in CLIENT_ARGUMENTS)

VALUE_PREAMBLE = """\
#include "api.hpp"
#include <concepts>
template<class C, bool Seed, int... V> concept HasAddress = requires {
    { &C::template operator()<api::Neither, Seed, V...> } -> std::same_as<int (*)(api::Neither&&, int)>;
};
"""


def _value_client(pack: tuple[bool, ...], seed: bool) -> str:
    arguments = "".join(f", {int(value)}" for value in pack)
    return f"static_assert(HasAddress<api::Callback, {str(seed).lower()}{arguments}>);"


VALUE_CLIENTS = tuple(_value_client(pack, seed) for pack, seed in CLIENT_ARGUMENTS)


def _evaluate(operator: str, pack: tuple[bool, ...], seed: bool) -> bool:
    if operator == "&&":
        return all(pack) and seed
    return any(pack) or seed


def expected_acceptance(form: int) -> tuple[bool, ...]:
    operator, spelling = FORMS[form]
    return tuple(
        _evaluate(operator, pack, not seed if spelling == "!Seed" else seed)
        for pack, seed in CLIENT_ARGUMENTS
    )


def value_acceptance(form: int) -> tuple[bool, ...]:
    operator, spelling, target = VALUE_FORMS[form]
    return tuple(
        _evaluate(
            operator,
            tuple(value == bool(target) for value in pack),
            not seed if spelling == "!Seed" else seed,
        )
        for pack, seed in CLIENT_ARGUMENTS
    )


def literal_acceptance(operator: str, seed: bool | None) -> tuple[bool, ...]:
    initializer = (operator == "&&") if seed is None else seed
    return tuple(_evaluate(operator, pack, initializer) for pack, _ in CLIENT_ARGUMENTS)
