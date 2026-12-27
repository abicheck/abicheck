# SPDX-License-Identifier: Apache-2.0
"""Whether a header spelling can name the type an Itanium name encodes.

A mangled name states a parameter's canonical type: every typedef replaced,
every defaulted template argument written out. A header may spell the same type
in many ways. ``accessor<float>`` and ``accessor<float, 1, access_mode::read>``
both name ``accessor<float, 1, (mode)1024, (target)2014>``, and ``float4`` names
``vec<float, 4>``.

:func:`spelling_match` reads a spelling against the encoded type and answers
how far the text itself agrees:

* ``NAMED``: the same type name with the same indirections, and every template
  argument written in the header is the encoded one. Arguments the header leaves
  out are the template's defaults;
* ``CONSTANT``: as ``NAMED``, but an argument is a named constant
  (``access_mode::read``) where the encoding has a value;
* ``TEMPLATE``: the same template with the same indirections, but an argument or a
  scope has another name, which can be an alias;
* ``ALIAS``: another user type name, which can be a typedef or an alias
  template for the encoded type;
* ``None``: the text contradicts the encoding (another builtin, pointer level,
  qualifier or template argument), or it is outside this grammar.

Only ``NAMED`` and ``CONSTANT`` compare every name. The weaker answers identify a
type only where something else, such as an unchanged mangled name, does.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import IntEnum

from .specialization_spelling import split_top_level

__all__ = ["BUILTIN_TYPE_NAMES", "SpellingMatch", "spelling_match"]

BUILTIN_TYPE_NAMES = frozenset(
    {
        "void",
        "bool",
        "char",
        "wchar_t",
        "char8_t",
        "char16_t",
        "char32_t",
        "short",
        "int",
        "long",
        "signed",
        "unsigned",
        "float",
        "double",
        "__int128",
        "_Bool",
        "auto",
    }
)


class SpellingMatch(IntEnum):
    """Ordered from the weakest agreement to the strongest."""

    ALIAS = 0
    TEMPLATE = 1
    CONSTANT = 2
    NAMED = 3


_CV = frozenset({"const", "volatile"})
_TAGS = frozenset({"struct", "class", "union", "enum", "typename"})
_WORD = re.compile(r"\s*(?:([A-Za-z_]\w*(?:\s*::\s*[A-Za-z_]\w*)*)|(::)|(&&|[*&]))")
#: ``const ::Box``: the scope operator belongs to the name, not to the keyword.
_GLOBAL_SCOPE = re.compile(rf"\b({'|'.join(sorted(_CV | _TAGS))})\s*::(?=\s*[A-Za-z_])")
#: A non-type argument as the demangler prints it: ``4``, ``4ul``, ``(mode)3``.
_ENCODED_VALUE = re.compile(r"^(?:\([^()]*\))?(-?\d+)[a-zA-Z]*$")
_LITERAL = re.compile(r"^(-?(?:0[xX][0-9a-fA-F]+|\d+))[uUlLzZ]*$")
_CONSTANT_NAME = re.compile(r"^(?:::\s*)?[A-Za-z_]\w*(?:\s*(?:::)\s*[A-Za-z_]\w*)*$")
_DECLARATOR = re.compile(r"\(\s*(\*[\s*]*|&&?)\s*\)\s*\(")
_BOOLEAN = {"true": 1, "false": 0}


@dataclass(frozen=True)
class _Spelled:
    """``name<arguments>`` plus, per indirection level, sigil and qualifiers."""

    leaf: str
    #: The scopes written before the name.
    scopes: tuple[str, ...]
    #: Each enclosing class template with its arguments, for a nested class.
    outer: tuple[tuple[str, tuple[str, ...]], ...]
    arguments: tuple[str, ...] | None
    levels: tuple[tuple[str, frozenset[str]], ...]


def _closing(text: str, start: int) -> int:
    """The index of the ``>`` closing the ``<`` at *start*, or -1."""
    depth = parens = 0
    for i in range(start, len(text)):
        char = text[i]
        if char in "([":
            parens += 1
        elif char in ")]":
            parens -= 1
        elif parens:
            continue
        elif char == "<":
            depth += 1
        elif char == ">":
            depth -= 1
            if depth == 0:
                return i
    return -1


def _integer_name(words: list[str]) -> str:
    """One name for each set of equivalent integer specifiers."""
    kept = list(words)
    if len(kept) > 1 and "int" in kept:
        kept.remove("int")
    if "signed" in kept and "char" not in kept:
        kept.remove("signed")
    return " ".join(sorted(kept)) or "int"


def _spelled(text: str) -> _Spelled | None:
    """*text* as a named type with pointers and references, or ``None``."""
    names: list[str] = []
    scopes: tuple[str, ...] = ()
    outer: list[tuple[str, tuple[str, ...]]] = []
    arguments: tuple[str, ...] | None = None
    levels: list[tuple[str, frozenset[str]]] = []
    sigil = ""
    cv: set[str] = set()
    at = 0
    text = _GLOBAL_SCOPE.sub(r"\1 ", text.strip())
    while at < len(text):
        if text[at] == "<" and names and not levels and not sigil:
            end = _closing(text, at)
            if end < 0:
                return None
            arguments = tuple(
                part.strip()
                for part in split_top_level(text[at + 1 : end], ",")
                if part.strip()
            )
            at = end + 1
            nested = re.match(r"\s*::\s*(?:template\s+)?([A-Za-z_]\w*)", text[at:])
            if nested:
                outer.append((names[0], arguments))
                scopes, names, arguments = (), [nested[1]], None
                at += nested.end()
            continue
        match = _WORD.match(text, at)
        if match is None:
            return None  # an array, a function type, a member pointer
        at = match.end()
        word, _, mark = match.groups()
        if mark:
            levels.append((sigil, frozenset(cv)))
            sigil, cv = mark, set()
        elif word in _CV:
            cv.add(word)
        elif word and word not in _TAGS:
            if levels or sigil or arguments is not None:
                return None
            *before, name = re.split(r"\s*::\s*", word)
            scopes = (*scopes, *before)
            names.append(name)
    levels.append((sigil, frozenset(cv)))
    if not names:
        return None
    if len(names) > 1 and not BUILTIN_TYPE_NAMES.issuperset(names):
        return None
    leaf = names[0] if len(names) == 1 else _integer_name(names)
    if len(names) == 1 and leaf in ("signed", "unsigned"):
        leaf = _integer_name([leaf, "int"])
    return _Spelled(leaf, scopes, tuple(outer), arguments, tuple(levels))


def _argument_match(spelled: str, encoded: str) -> SpellingMatch | None:
    value = _ENCODED_VALUE.match(encoded)
    if not value and encoded not in _BOOLEAN:
        match = spelling_match(spelled, encoded, parameter=False)
        return SpellingMatch.TEMPLATE if match is SpellingMatch.ALIAS else match
    want = int(value[1]) if value else _BOOLEAN[encoded]
    literal = _LITERAL.match(spelled)
    if literal:
        have = int(literal[1], 0 if "x" in literal[1].lower() else 10)
    elif spelled in _BOOLEAN:
        have = _BOOLEAN[spelled]
    elif _CONSTANT_NAME.match(spelled) and spelled not in BUILTIN_TYPE_NAMES:
        return SpellingMatch.CONSTANT
    else:
        return None
    return SpellingMatch.NAMED if have == want else None


def _arguments_match(
    spelled: tuple[str, ...], encoded: tuple[str, ...]
) -> SpellingMatch | None:
    """The weakest match of the written arguments."""
    if len(spelled) > len(encoded):
        return None
    return _weakest(map(_argument_match, spelled, encoded))


def _weakest(matches: Iterable[SpellingMatch | None]) -> SpellingMatch | None:
    weakest = SpellingMatch.NAMED
    for match in matches:
        if match is None:
            return None
        weakest = min(weakest, match)
    return weakest


def _scope_match(have: _Spelled, want: _Spelled) -> SpellingMatch | None:
    """Whether the scopes written in the header are the encoded ones, in order.

    A header can leave out any of them. It can also use a namespace alias, so
    another name is not a contradiction. A nested class's enclosing template is
    read like the type itself.
    """
    names = iter((*want.scopes, *(name for name, _ in want.outer)))
    written = (*have.scopes, *(name for name, _ in have.outer))
    if not all(scope in names for scope in written):
        return SpellingMatch.TEMPLATE
    if not have.outer:
        return SpellingMatch.TEMPLATE if want.outer else SpellingMatch.NAMED
    if len(have.outer) != len(want.outer):
        return SpellingMatch.TEMPLATE
    return _weakest(
        _arguments_match(a, b)
        for (_, a), (_, b) in zip(have.outer, want.outer, strict=True)
    )


def _function_type(text: str) -> tuple[str, str, tuple[str, ...]] | None:
    """``(result, "", parameters)`` of ``R (P...)``, or ``None``."""
    result, bracket, rest = text.partition("(")
    first = text.find("<")
    if 0 <= first < len(result):  # ``vec<float, 4> (P...)``
        close = _closing(text, first)
        if close < 0:
            return None
        result, bracket, rest = text[close:].partition("(")
        result = text[:close] + result
    if not (bracket and result.strip() and rest.endswith(")")):
        return None
    depth = 1
    for char in rest[:-1]:
        depth += (char == "(") - (char == ")")
        if depth == 0:
            return None  # a declarator, not the parameter list
    kept = tuple(p.strip() for p in split_top_level(rest[:-1], ","))
    return result.strip(), "", tuple(p for p in kept if p not in ("", "void"))


def _function_pointer(text: str) -> tuple[str, str, tuple[str, ...]] | None:
    """``(result, declarator, parameters)`` of ``R (*)(P...)``, or ``None``."""
    opening = _DECLARATOR.search(text)
    if opening is None or not text.endswith(")"):
        return _function_type(text)
    first = text.find("<", 0, opening.start())
    if first >= 0 and _closing(text, first) > opening.start():
        return None  # the pointer is inside a template argument
    parameters = split_top_level(text[opening.end() : -1], ",")
    kept = tuple(p.strip() for p in parameters if p.strip() not in ("", "void"))
    return text[: opening.start()].strip(), "".join(opening[1].split()), kept


def _function_pointer_match(spelled: str, encoded: str) -> SpellingMatch | None:
    have, want = _function_pointer(spelled), _function_pointer(encoded)
    if have is None or want is None:
        same = "".join(spelled.split()) == "".join(encoded.split())
        return SpellingMatch.NAMED if same else None
    if have[1] != want[1] or len(have[2]) != len(want[2]):
        return None
    match = _weakest(
        (
            spelling_match(have[0], want[0], parameter=False),
            *(spelling_match(a, b) for a, b in zip(have[2], want[2], strict=True)),
        )
    )
    return SpellingMatch.TEMPLATE if match is SpellingMatch.ALIAS else match


def spelling_match(
    spelled: str, encoded: str, *, parameter: bool = True
) -> SpellingMatch | None:
    """How the header text *spelled* agrees with the demangled *encoded* type.

    A *parameter*'s own top-level qualifiers are not part of the function's
    type and are ignored; those of a template argument are.
    """
    have, want = _spelled(spelled), _spelled(encoded)
    if have is None or want is None:
        return _function_pointer_match(spelled.strip(), encoded.strip())
    if have.leaf != want.leaf:
        if set(have.leaf.split()) & BUILTIN_TYPE_NAMES:
            return None
        return SpellingMatch.ALIAS
    levels, expected = have.levels, want.levels
    if parameter:
        levels = (*levels[:-1], (levels[-1][0], frozenset()))
        expected = (*expected[:-1], (expected[-1][0], frozenset()))
    if levels != expected:
        return None
    scope = _scope_match(have, want)
    if have.arguments is None:
        # Inside the class itself its name alone means the instantiation.
        return scope
    if want.arguments is None:
        return None
    return _weakest((scope, _arguments_match(have.arguments, want.arguments)))
