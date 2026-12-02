"""Equivalent spellings of exact promoted character values in constexpr int."""

from __future__ import annotations

from itertools import product

HEAD = "c-char"
MIN_EDITION = 2020
EXTENDED_HEADS = (
    "basic-c-char",
    "numeric-escape-sequence",
    "simple-escape-sequence-char",
    "simple-hexadecimal-digit-sequence",
    "simple-octal-digit-sequence",
)
EXTENDED_EDITION = 2023
SUBJECT = "fixture::amount"
VALUES = (-1, 10, 65, 255)
STATES = tuple(product(range(4), range(4)))
State = tuple[int, int]


def value(state: State) -> int:
    return VALUES[state[0]]


def header(state: State, edition: int) -> str:
    meaning, spelling = state
    hex_high = r"'\x{ff}'" if edition >= EXTENDED_EDITION else r"'\xFF'"
    octal_linefeed = r"'\o{12}'" if edition >= EXTENDED_EDITION else r"'\x0a'"
    spellings = (
        (r"'\xff'", r"'\377'", hex_high, "-1"),
        (r"'\n'", r"'\012'", octal_linefeed, "10"),
        ("'A'", r"'\101'", r"'\x41'", "65"),
        (r"U'\u00ff'", r"U'\377'", r"U'\xff'", "255"),
    )
    return (
        'extern "C" int anchor();\n'
        f"namespace fixture {{ inline constexpr int amount = {spellings[meaning][spelling]}; }}\n"
    )


def client(expected: int) -> str:
    return f'#include "api.hpp"\nstatic_assert({SUBJECT} == {expected});\n'
