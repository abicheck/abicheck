# SPDX-License-Identifier: Apache-2.0
"""Read identifier spellings from UTF-8 C++ source text."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator

UNIVERSAL_CHARACTER = re.compile(
    r"\\(?:u\{(?P<delimited>[0-9A-Fa-f]+)\}|u(?P<short>[0-9A-Fa-f]{4})"
    r"|U(?P<long>[0-9A-Fa-f]{8})|N\{(?P<name>[^{}\r\n]+)\})"
)
_ASCII_IDENTIFIER = re.compile(rb"\b[A-Za-z_]\w*\b")


def decode_universal_character(match: re.Match[str]) -> str:
    name = match.group("name")
    if name is None:
        digits = match.group("delimited") or match.group("short") or match.group("long")
        value = int(digits, 16)
        if value > 0x10FFFF:
            raise ValueError("universal character name out of range")
        return chr(value)
    character = unicodedata.lookup(name)
    if len(character) != 1:
        raise ValueError("a universal character name designates one character")
    return character


def _identifier_character(match: re.Match[str]) -> str:
    try:
        character = decode_universal_character(match)
    except (KeyError, ValueError):
        return "\ufffd"
    return character if ("a" + character).isidentifier() else "\ufffd"


def identifier_tokens(content: bytes) -> Iterator[str]:
    """Yield whole XID tokens in NFC after the caller masks non-code regions."""
    if content.isascii() and not any(
        escape in content for escape in (b"\\u", b"\\U", b"\\N{")
    ):
        yield from (
            match[0].decode("ascii") for match in _ASCII_IDENTIFIER.finditer(content)
        )
        return

    text = UNIVERSAL_CHARACTER.sub(
        _identifier_character, content.decode("utf-8", errors="replace")
    )
    start = 0
    for index, char in enumerate(text + " "):
        # A continuation-only character belongs to the whole token. In
        # particular, a digit or middle dot must never split off an ASCII name.
        if ("a" + char).isidentifier():
            continue
        word = text[start:index]
        if word.isidentifier() and unicodedata.is_normalized("NFC", word):
            yield word
        start = index + 1
