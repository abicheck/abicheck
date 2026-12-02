"""Unary logical folds over packs on a direct explicit-object lambda alias."""

from __future__ import annotations

from .lambda_constraints import (
    State,
    accepts,
    header_with_declarator,
    requires_declarator,
)

HEADS = ("lambda-declarator", "requires-clause", "type-constraint", "fold-expression")
PACKS = (
    (False,),
    (),
    (True, False),
    (True,),
    (False, True),
    (False, False),
    (True, True),
    (True, False, True),
)


def _pack_header(declarator: str) -> str:
    return header_with_declarator(
        declarator,
        independent="<class Self, class... Args>(this Self&&, Args&&...) -> int"
        " requires (HasA<Args> || ...)",
        untouched="<class Self, class... Args>(this Self&&, Args&&...) -> int",
        result="0",
    )


def header(state: State, *, left: bool = False) -> str:
    mask, trailing = state
    receiver, pack = ("Receiver", "Elements") if trailing else ("Self", "Args")
    return _pack_header(
        requires_declarator(
            (f"class {receiver}", f"class... {pack}"),
            f"this {receiver}&&, {pack}&&...",
            _fold_constraints(mask, f"HasA<{pack}>", left),
            trailing,
        )
    )


def _fold_constraints(mask: int, predicate: str, left: bool) -> str:
    return " && ".join(
        f"(... {op} {predicate})" if left else f"({predicate} {op} ...)"
        for bit, op in enumerate(("&&", "||"))
        if mask & (1 << bit)
    )


def value_header(
    state: State, *, left: bool = False, literal: int | None = None
) -> str:
    mask, trailing = state
    receiver, pack = ("Receiver", "Numbers") if trailing else ("Self", "Values")
    argument = pack if literal is None else f"{pack}, {literal}"
    return header_with_declarator(
        requires_declarator(
            (f"class {receiver}", f"int... {pack}"),
            f"this {receiver}&&, int n",
            _fold_constraints(mask, f"Enabled<{argument}>", left),
            trailing,
        ),
        independent="<class Self, int... Values>(this Self&&, int n) -> int"
        " requires (Enabled<Values> || ...)",
        untouched="<class Self, int... Values>(this Self&&, int n) -> int",
        extra_concepts="template<int Value, int Expected = 1> concept Enabled = Value == Expected;\n",
    )


NAMED_TYPE_CONSTRAINT = _pack_header(
    "<class Self, HasA... Args>(this Self&&, Args&&...) -> int"
)
MACRO_FOLD = "#define FOLD_AND &&\n" + _pack_header(
    "<class Self, class... Args>(this Self&&, Args&&...) -> int requires (HasA<Args> FOLD_AND ...)"
)
BINARY_FOLD = _pack_header(
    "<class Self, class... Args>(this Self&&, Args&&...) -> int"
    " requires (HasA<Args> && ... && (true && true))"
)

CLIENT_PREAMBLE = """\
#include "api.hpp"
#include <concepts>
template<class C, class... A> concept HasAddress = requires {
    { &C::template operator()<api::Neither, A...> } -> std::same_as<int (*)(api::Neither&&, A&&...)>;
};
"""


def _client(pack: tuple[bool, ...]) -> str:
    arguments = "".join(
        ", api::OnlyA" if marked else ", api::Neither" for marked in pack
    )
    return f"static_assert(HasAddress<api::Callback{arguments}>);"


CLIENTS = tuple(_client(pack) for pack in PACKS)

VALUE_PREAMBLE = """\
#include "api.hpp"
#include <concepts>
template<class C, int... V> concept HasAddress = requires {
    { &C::template operator()<api::Neither, V...> } -> std::same_as<int (*)(api::Neither&&, int)>;
};
"""


def _value_client(pack: tuple[bool, ...]) -> str:
    arguments = "".join(f", {int(marked)}" for marked in pack)
    return f"static_assert(HasAddress<api::Callback{arguments}>);"


VALUE_CLIENTS = tuple(_value_client(pack) for pack in PACKS)


def client_mask(pack: tuple[bool, ...]) -> int:
    return int(all(pack)) + 2 * int(any(pack))


def expected_acceptance(mask: int, *, literal: bool = True) -> tuple[bool, ...]:
    return tuple(
        accepts(mask, client_mask(tuple(value == literal for value in pack)))
        for pack in PACKS
    )
