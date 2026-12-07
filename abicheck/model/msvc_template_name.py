# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""The template structure of an MSVC-decorated C++ export, parsed structurally.

ADR-049's 2026-12-06 amendment admits an exported instantiation of a public
template over public arguments. Its Itanium reading goes through the
demangler; an MSVC-decorated export (a PE built with ``cl`` or
``clang --target=*-windows-msvc``) has none in this codebase
(``abicheck.demangle``), so the same ``mylib::sum<int>`` stayed unadmitted on
PE while ELF admitted it.

:func:`msvc_template_entity` reads the subset the amendment needs and
returns ``None`` for every other form, so an unmodelled export stays
unadmitted rather than guessed:

* a qualified name ``<component>@...@@``, components innermost first, each a
  plain identifier, a template ``?$<name>@<args>@``, or (leaf only) a
  constructor ``?0`` or destructor ``?1``;
* template arguments that are builtin types (``H`` int, ``_N`` bool, ...) or
  classes/structs/unions ``V``/``U``/``T`` named by the same grammar.

Name back-references (a digit), pointers, references, non-type arguments
and anonymous namespaces are not modelled.
"""

from __future__ import annotations

from dataclasses import dataclass

#: Builtin type codes (one letter) and their C++ spelling.
_BUILTIN_1 = {
    "C": "signed char",
    "D": "char",
    "E": "unsigned char",
    "F": "short",
    "G": "unsigned short",
    "H": "int",
    "I": "unsigned int",
    "J": "long",
    "K": "unsigned long",
    "M": "float",
    "N": "double",
    "O": "long double",
}
#: Builtin type codes behind the ``_`` escape.
_BUILTIN_2 = {
    "_N": "bool",
    "_J": "long long",
    "_K": "unsigned long long",
    "_W": "wchar_t",
}
_RECORD_CODES = frozenset("VUT")
_STRUCTOR_CODES = {"?0": "{ctor}", "?1": "{dtor}"}


@dataclass(frozen=True)
class MsvcTemplateEntity:
    """The entity an MSVC export names: its scope components outermost
    first, the positions of the template components, and each template
    component's argument spellings."""

    components: tuple[str, ...]
    template_positions: frozenset[int]
    arguments: tuple[tuple[str, ...], ...]


def _identifier(s: str, i: int) -> tuple[str, int] | None:
    end = s.find("@", i)
    if end <= i:
        return None
    name = s[i:end]
    if name[0].isdigit() or not (name.replace("_", "a").isalnum()):
        return None
    return name, end + 1


def _type(s: str, i: int) -> tuple[str, int] | None:
    """One template argument's type spelling, and the index after it."""
    two = s[i : i + 2]
    if two in _BUILTIN_2:
        return _BUILTIN_2[two], i + 2
    one = s[i : i + 1]
    if one in _BUILTIN_1:
        return _BUILTIN_1[one], i + 1
    if one and one in _RECORD_CODES:
        parsed = _qualified(s, i + 1, leaf_structors=False)
        if parsed is None:
            return None
        entity, j = parsed
        return "::".join(entity[0]), j
    return None


def _template(s: str, i: int) -> tuple[str, tuple[str, ...], int] | None:
    """``?$<name>@<args>@`` at *i*: name, argument spellings, index after."""
    head = _identifier(s, i + 2)
    if head is None:
        return None
    name, j = head
    args: list[str] = []
    while j < len(s) and s[j] != "@":
        arg = _type(s, j)
        if arg is None:
            return None
        spelled, j = arg
        args.append(spelled)
    if j >= len(s) or not args:
        return None
    return name, tuple(args), j + 1


def _qualified(
    s: str, i: int, *, leaf_structors: bool
) -> (
    tuple[tuple[tuple[str, ...], frozenset[int], tuple[tuple[str, ...], ...]], int]
    | None
):
    """A qualified name at *i*, terminated by an empty component (``@``)."""
    comps: list[str] = []
    templates: list[int] = []
    arguments: list[tuple[str, ...]] = []
    first = True
    while True:
        if i >= len(s):
            return None
        if s[i] == "@":
            i += 1
            break
        structor = _STRUCTOR_CODES.get(s[i : i + 2])
        if first and leaf_structors and structor is not None:
            comps.append(structor)
            i += 2
        elif s.startswith("?$", i):
            parsed = _template(s, i)
            if parsed is None:
                return None
            name, args, i = parsed
            templates.append(len(comps))
            arguments.append(args)
            comps.append(name)
        else:
            ident = _identifier(s, i)
            if ident is None:
                return None
            name, i = ident
            comps.append(name)
        first = False
    if not comps:
        return None
    n = len(comps)
    outer = tuple(reversed(comps))
    positions = frozenset(n - 1 - p for p in templates)
    return (outer, positions, tuple(reversed(arguments))), i


def msvc_template_entity(symbol: str) -> MsvcTemplateEntity | None:
    """The template structure of MSVC-decorated *symbol*, or ``None`` when it
    names no template or uses a form this parser does not model."""
    if not symbol.startswith("?"):
        return None
    parsed = _qualified(symbol, 1, leaf_structors=True)
    if parsed is None:
        return None
    (components, positions, arguments), _ = parsed
    if not positions:
        return None
    return MsvcTemplateEntity(components, positions, arguments)
