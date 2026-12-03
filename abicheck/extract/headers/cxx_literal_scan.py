# SPDX-License-Identifier: Apache-2.0
"""Mask literal contents while preserving C++ text offsets."""

from __future__ import annotations

from ..cxx_digit_separator import is_digit_separator


def _raw_string_end(text: str, i: int) -> int | None:
    """If the ``"`` at *i* opens a C++11 raw string (``R"delim(...)delim"``,
    optionally prefixed ``u8``/``u``/``U``/``L``), the index just past its
    closing quote; otherwise ``None``. Its contents may hold unescaped
    quotes, so it must be consumed by its own delimiter, not by the next
    ``"``. An unterminated raw string runs to the end of *text*."""
    if i == 0 or text[i - 1] != "R":
        return None
    j = i - 1
    while j > 0 and text[j - 1] in "u8UL":
        j -= 1
    if j > 0 and (text[j - 1].isalnum() or text[j - 1] == "_"):
        return None  # `FOOR"..."`: the R ends an identifier, not a prefix
    open_paren = text.find("(", i + 1)
    if open_paren == -1 or open_paren - i - 1 > 16:
        return None
    delim = text[i + 1 : open_paren]
    if any(c in delim for c in ' ()\\\t\n"'):
        return None
    close = text.find(")" + delim + '"', open_paren + 1)
    return len(text) if close == -1 else close + len(delim) + 2


def blank_cxx_literals(text: str) -> str:
    """*text* with the contents of every string and character literal replaced
    by spaces (quotes kept, length preserved), so a ``,``/``(``/``)`` inside a
    default argument such as ``"a,b"`` or ``','`` is never read as syntax."""
    out = list(text)
    quote: str | None = None
    i = 0
    while i < len(text):
        ch = text[i]
        if quote is None:
            raw_end = _raw_string_end(text, i) if ch == '"' else None
            if raw_end is not None:
                for k in range(i + 1, raw_end - 1):
                    out[k] = " "
                i = raw_end
                continue
            if ch == '"' or (ch == "'" and not is_digit_separator(text, i)):
                quote = ch
        elif ch == "\\":
            out[i] = " "
            if i + 1 < len(text):
                out[i + 1] = " "
            i += 2
            continue
        elif ch == quote:
            quote = None
        else:
            out[i] = " "
        i += 1
    return "".join(out)
