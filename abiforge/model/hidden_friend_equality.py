"""Defaulted hidden equality with independent declaration state and access section."""

from __future__ import annotations

from enum import IntEnum, StrEnum
from itertools import product


class State(IntEnum):
    CALLABLE = 0
    DELETED = 1
    ABSENT = 2


class Outcome(StrEnum):
    ACCEPTED = "accepted"
    DELETED = "deleted"
    ABSENT = "absent"
    QUALIFIED_UNAVAILABLE = "qualified-unavailable"


Variant = tuple[State, bool]
Row = tuple[Variant, Variant, int]
VARIANTS = tuple(product(State, (False, True)))
HEAD = "equality-expression"
SYMBOL = "_ZN3apieqERKNS_1PES2_"
CLIENTS = (
    "int use() { return anchor(); }",
    "bool use(const api::P& a, const api::P& b) { return operator==(a, b); }",
    "bool use(const api::P& a, const api::P& b) { return a == b; }",
    "bool use(const api::P& a, const api::P& b) { return api::operator==(a, b); }",
)


def header(state: State, private: bool) -> str:
    equality_body = (
        "= delete;" if state is State.DELETED else "{ return value == other.value; }"
    )
    section = "private" if private else "public"
    friend = (
        ""
        if state is State.ABSENT
        else "  friend constexpr bool operator==(const P&, const P&) = default;\n"
    )
    return (
        "namespace api {\n"
        f"struct Leaf {{ int value; constexpr bool operator==(const Leaf& other) const {equality_body} }};\n"
        f"struct P {{ Leaf value;\n{section}:\n"
        f"{friend}"
        "};\n"
        "}\n"
        'extern "C" int anchor();\n'
    )


def expected(state: State, client: int) -> Outcome:
    if client == 0:
        return Outcome.ACCEPTED
    if client == 3:
        return Outcome.QUALIFIED_UNAVAILABLE
    return (Outcome.ACCEPTED, Outcome.DELETED, Outcome.ABSENT)[state]
