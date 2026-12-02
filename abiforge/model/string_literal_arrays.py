"""Independent payload edits and spellings for direct narrow string arrays."""

from __future__ import annotations

from itertools import product

HEADS = ("d-char", "r-char", "s-char")
MIN_EDITION = 2020
SUBJECT = "fixture::word"
STATES = tuple(product(range(2), range(2), range(4)))
State = tuple[int, int, int]


def semantics(state: State) -> int:
    first, tail, _ = state
    return 2 * first + tail


def initialized_bytes(state: State) -> bytes:
    first, tail, _ = state
    return bytes((97 if not first else 122, 0, 98 if tail else 0, 0, 0))


def header(state: State) -> str:
    first, tail, spelling = state
    char = "z" if first else "a"
    suffix = r"\0b" if tail else ""
    if spelling == 0:
        literal = f'"{char}{suffix}"'
    elif spelling == 1:
        literal = f'"\\x{ord(char):02x}" "{suffix}\\0"'
    else:
        delimiter = "tag_1" if spelling == 2 else "other"
        literal = f'R"{delimiter}({char}){delimiter}" "{suffix}"'
    return (
        'extern "C" int anchor();\n'
        f"namespace fixture {{ inline constexpr char word[5] = {literal}; }}\n"
    )


def client(state: State) -> str:
    checks = "\n".join(
        f"static_assert(static_cast<unsigned char>({SUBJECT}[{index}]) == {byte});"
        for index, byte in enumerate(initialized_bytes(state))
    )
    return f'#include "api.hpp"\nstatic_assert(sizeof({SUBJECT}) == 5);\n{checks}\n'
