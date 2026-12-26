# SPDX-License-Identifier: Apache-2.0
"""A resolved type's text as C and C++ write that type.

:mod:`.resolved_type` renders from the innermost type outward, which compares
well and reads badly: ``{(int)->void}*``. A report shows ``void (*)(int)``.
"""

from __future__ import annotations

import re

from .resolved_type import spells_unnamed_record

__all__ = ["declared_spelling"]

_QUALIFIER = re.compile(r" (?:const|volatile)$")
_BOUNDS = re.compile(r"(?:\[[^\[\]]*\])+$")
_ATTRIBUTE = re.compile(r" (__attribute__\(\(\w+\)\))")
_OPEN, _CLOSE = "<({[", ">)}]"


def _depths(text: str) -> list[int]:
    """The number of brackets open at each character; an arrow closes none."""
    depths, depth = [], 0
    for i, char in enumerate(text):
        if char in _CLOSE and not (char == ">" and text[i - 1 : i] == "-"):
            depth -= 1
        depths.append(depth)
        if char in _OPEN:
            depth += 1
    if depth:
        raise ValueError(text)
    return depths


def _items(text: str) -> list[str]:
    if not text:
        return []
    depths = _depths(text)
    commas = [i for i, c in enumerate(text) if c == "," and not depths[i]]
    starts = [0, *(i + 1 for i in commas)]
    return [text[a:b].strip() for a, b in zip(starts, [*commas, len(text)])]


def _named(name: str) -> str:
    """A name with the types among its template arguments written out."""
    if "{(" not in name and "]" not in name:
        return name
    depths = _depths(name)
    start = name.find("<")
    if start < 0:
        raise ValueError(name)
    end = next(i for i in range(start + 1, len(name)) if depths[i] == 0)
    arguments = ", ".join(_declared(a, "") for a in _items(name[start + 1 : end]))
    return f"{name[:start]}<{arguments}>{_named(name[end + 1 :])}"


def _function(body: str, inner: str) -> str:
    depths = _depths(body)
    close = next(i for i, c in enumerate(body) if c == ")" and not depths[i])
    arrow = next(
        i for i in range(close, len(body)) if body[i : i + 2] == "->" and not depths[i]
    )
    suffix = body[close + 1 : arrow]
    if inner:
        # A convention stands with the pointer to its function.
        attributes = "".join(f"{a} " for a in _ATTRIBUTE.findall(suffix))
        inner, suffix = f"({attributes}{inner})", _ATTRIBUTE.sub("", suffix)
    parameters = ", ".join(_declared(p, "") for p in _items(body[1:close]))
    return _declared(body[arrow + 2 :], f"{inner}({parameters}){suffix}")


def _after(qualifiers: str, inner: str) -> str:
    space = " " if qualifiers and re.match(r"\w", inner) else ""
    return qualifiers + space + inner


def _declared(text: str, inner: str) -> str:
    rest, qualifiers = text, ""
    while match := _QUALIFIER.search(rest):
        rest, qualifiers = rest[: match.start()], match[0] + qualifiers
    if rest.endswith("::*"):
        depths = _depths(rest)
        space = next(
            i for i in range(len(rest) - 1, 0, -1) if rest[i] == " " and not depths[i]
        )
        owner = _named(rest[space + 1 : -3])
        return _declared(rest[:space], f"{owner}::*" + _after(qualifiers, inner))
    if rest.endswith(("*", "&")):
        declarator = "&&" if rest.endswith("&&") else rest[-1]
        return _declared(
            rest.removesuffix(declarator), declarator + _after(qualifiers, inner)
        )
    if match := _BOUNDS.search(rest):
        return _declared(
            rest[: match.start()], (f"({inner})" if inner else "") + match[0]
        )
    if rest.startswith("{(") and rest.endswith("}"):
        return _function(rest[1:-1], inner)
    if "{" in rest[:1]:
        raise ValueError(text)
    gap = " " if inner and inner[0] != "[" else ""
    return _named(rest) + qualifiers + gap + inner


def declared_spelling(text: str) -> str:
    """*text* as a declaration writes it. A text that already reads so, or that
    spells a record by its members, stays as it is."""
    if spells_unnamed_record(text) or not ("{(" in text or "]" in text):
        return text
    try:
        return _declared(text, "")
    except (ValueError, StopIteration):
        return text
