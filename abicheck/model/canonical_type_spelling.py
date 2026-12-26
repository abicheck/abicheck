# SPDX-License-Identifier: Apache-2.0
"""One spelling per C++ type, for the canonical slot rows of a snapshot.

A declarator is written after the type it derives from, so the text reads from
left to right without parentheses: ``int[3]*`` is a pointer to an array and
``int*[3]`` an array of pointers. Qualifiers follow what they qualify. Two
types are the same type exactly when their texts are equal.
"""

from __future__ import annotations

import re
from collections.abc import Collection

__all__ = [
    "ARITHMETIC_WORDS",
    "adjusted_parameter",
    "arithmetic_name",
    "builtin_canonical_spelling",
    "qualified_spelling",
    "reference_to",
]

#: The keywords that name an arithmetic type or ``void``.
ARITHMETIC_WORDS = frozenset(
    "void char short int long signed unsigned float double bool wchar_t "
    "char8_t char16_t char32_t __int128".split()
)
_CV = ("const", "volatile")
_TOKEN = re.compile(r"\s*([A-Za-z_]\w*|&&|[*&]|\[\d+\])")


def arithmetic_name(words: Collection[str]) -> str:
    """One name for each set of equivalent specifiers ([dcl.type.simple])."""
    kept = list(words)
    if len(kept) > 1 and "int" in kept:
        kept.remove("int")
    if "signed" in kept and "char" not in kept:
        kept.remove("signed")
    return " ".join(sorted(kept)) or "int"


def qualified_spelling(text: str, qualifiers: Collection[str]) -> str:
    """*text* with *qualifiers* added; a reference takes none."""
    if not qualifiers or text.endswith("&"):
        return text
    held = set(qualifiers)
    while (last := text.rpartition(" "))[2] in _CV:
        held.add(last[2])
        text = last[0]
    return " ".join([text, *(q for q in _CV if q in held)])


def reference_to(text: str, sigil: str) -> str:
    """A reference to *text*, collapsed when *text* is one ([dcl.ref]/6)."""
    if text.endswith("&&"):
        return text if sigil == "&&" else text[:-1]
    return text if text.endswith("&") else text + sigil


def adjusted_parameter(text: str) -> str:
    """The type a caller sees for a parameter written as *text* ([dcl.fct]/5)."""
    if text.endswith("]"):
        # The last bound is the outermost one.
        return text[: text.rindex("[")] + "*"
    if text.startswith("(") and not text.endswith(("*", "&")):
        return text + "*"
    while (last := text.rpartition(" "))[2] in _CV:
        text = last[0]
    return text


def builtin_canonical_spelling(spelling: str) -> str | None:
    """The canonical text of a type written with keywords and declarators alone.

    ``None`` for anything else: a name means what its scope says it means.
    """
    tokens: list[str] = []
    position = 0
    spelling = spelling.strip()
    while position < len(spelling):
        match = _TOKEN.match(spelling, position)
        if match is None:
            return None
        tokens.append(match[1])
        position = match.end()
    words: list[str] = []
    qualifiers: set[str] = set()
    at = 0
    while at < len(tokens) and (tokens[at] in ARITHMETIC_WORDS or tokens[at] in _CV):
        (qualifiers.add if tokens[at] in _CV else words.append)(tokens[at])
        at += 1
    if not words:
        return None
    text = qualified_spelling(arithmetic_name(words), qualifiers)
    rest = tokens[at:]
    bounds = [t for t in rest if t.startswith("[")]
    if bounds and rest[-len(bounds) :] != bounds:
        return None
    for token in rest[: len(rest) - len(bounds)]:
        if token == "*":
            if text.endswith("&"):
                return None
            text += "*"
        elif token in ("&", "&&"):
            text = reference_to(text, token)
        elif token in _CV:
            text = qualified_spelling(text, (token,))
        else:
            return None
    # The outermost bound is written first and applied last.
    return text + "".join(reversed(bounds))
