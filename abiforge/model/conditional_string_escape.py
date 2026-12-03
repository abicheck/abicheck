"""Basic string characters and conditional escapes with GNU literal encoding."""

from __future__ import annotations

from .string_literal_arrays import SUBJECT, State

HEADS = (
    "basic-s-char",
    "conditional-escape-sequence",
    "conditional-escape-sequence-char",
)
MIN_EDITION = 2023
_BASIC_CHARS = ("é", "ø")
_ESCAPES = (r"\e", r"\q")
_ESCAPE_BYTES = (27, 113)
_EXTENT = 7


def initialized_bytes(state: State) -> bytes:
    first, second, _ = state
    return (
        _BASIC_CHARS[first].encode("utf-8") + bytes((_ESCAPE_BYTES[second],))
    ).ljust(_EXTENT, b"\0")


def header(state: State) -> str:
    first, second, form = state
    char = _BASIC_CHARS[first]
    spelling = f"\\u{ord(char):04x}" if form & 1 else char
    literal = f'"{spelling}{_ESCAPES[second]}"'
    initializer = f"{{({literal})}}" if form & 2 else literal
    return (
        'extern "C" int anchor();\n'
        f"namespace fixture {{ inline constexpr char word[{_EXTENT}] = {initializer}; }}\n"
    )


def client(state: State) -> str:
    checks = "\n".join(
        f"static_assert(static_cast<unsigned char>({SUBJECT}[{index}]) == {byte});"
        for index, byte in enumerate(initialized_bytes(state))
    )
    return f'#include "api.hpp"\nstatic_assert(sizeof({SUBJECT}) == {_EXTENT});\n{checks}\n'
