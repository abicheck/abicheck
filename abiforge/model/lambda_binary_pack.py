"""Logical binary folds with a Boolean initializer on explicit-object lambda aliases."""

from __future__ import annotations

from itertools import product

from .lambda_constraints import State, header_with_declarator, requires_declarator
from .lambda_pack_constraints import HEADS as HEADS, PACKS

FORMS = (("&&", "Seed"), ("&&", "!Seed"), ("||", "Seed"), ("||", "!Seed"))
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


def literal_acceptance(operator: str, seed: bool | None) -> tuple[bool, ...]:
    initializer = (operator == "&&") if seed is None else seed
    return tuple(_evaluate(operator, pack, initializer) for pack, _ in CLIENT_ARGUMENTS)
