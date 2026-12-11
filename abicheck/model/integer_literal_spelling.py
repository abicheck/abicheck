"""One spelling for a decimal integer literal in a template argument.

The demangler writes a non-type template argument with its type suffix
(``tag<1ul>``), a header and castxml without it (``tag<1>``). The template
parameter's own type fixes the argument's type, so the suffix is spelling
only and two names that differ only there name one specialization.
"""

from __future__ import annotations

__all__ = ["without_integer_literal_suffixes"]

_SUFFIXES = frozenset({"u", "l", "ul", "lu", "ll", "ull", "llu"})


def _is_word(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def without_integer_literal_suffixes(text: str) -> str:
    """*text* with the type suffix dropped from every decimal integer literal
    that stands alone (not part of an identifier like ``v1ul`` or a number
    like ``1.5l``). Idempotent."""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if not _is_word(ch):
            out.append(ch)
            i += 1
            continue
        j = i
        while j < n and _is_word(text[j]):
            j += 1
        word = text[i:j]
        digits = word.rstrip("uUlL")
        standalone = not (i and text[i - 1] == ".") and not (j < n and text[j] == ".")
        if standalone and digits.isdigit() and word[len(digits) :].lower() in _SUFFIXES:
            word = digits
        out.append(word)
        i = j
    return "".join(out)
