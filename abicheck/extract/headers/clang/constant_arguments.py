# SPDX-License-Identifier: Apache-2.0
"""One spelling for a constant in the types of a template pattern.

Clang prints an uninstantiated pattern as it was written: ``Arr<T, 1 + 1>``
stays that, though it is the type ``Arr<T, 2>`` ([temp.type]/1). A concrete
type is printed with the value already. :func:`with_constant_values` writes
the value for each template argument, array bound and pack index that is an
expression of literals. An expression that names anything keeps its text.
"""

from __future__ import annotations

import re

from ....model.macro_constants import evaluate
from ....model.macro_definitions import tokens_of

__all__ = ["with_constant_values"]

#: Where a constant can start, up to the first character of an expression.
_START = re.compile(r"(?<!<)[<,\[]\s*(?=[-+~!('\d]|true\b|false\b)")
#: How clang prints a literal of each type.
_SUFFIXES = {
    "int": "",
    "unsigned int": "U",
    "long": "L",
    "unsigned long": "UL",
    "long long": "LL",
    "unsigned long long": "ULL",
}


def _end(text: str, start: int) -> int | None:
    """Where the expression that starts at *start* ends."""
    depth = 0
    at = start
    while at < len(text):
        char = text[at]
        if depth == 0 and char in ",>]":
            return at
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
            if depth < 0:
                return None
        elif depth == 0 and char == "<":
            if text[at : at + 2] != "<<":
                return None
            at += 1
        at += 1
    return None


def _value(text: str) -> str | None:
    constant = evaluate(tokens_of(text), cxx=True)
    if constant is None:
        return None
    if constant.type == "bool":
        return "true" if constant.value else "false"
    suffix = _SUFFIXES.get(constant.type)
    return None if suffix is None else f"{constant.value}{suffix}"


def with_constant_values(text: str) -> str:
    """*text* with each constant expression of literals replaced by its value."""
    out: list[str] = []
    done = 0
    for match in _START.finditer(text):
        start = match.end()
        end = _end(text, start) if start >= done else None
        value = None if end is None else _value(text[start:end])
        if end is not None and value is not None:
            out += text[done:start], value
            done = end
    return "".join((*out, text[done:]))
