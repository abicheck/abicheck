# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""The template arguments of an Itanium-mangled entity, read structurally.

ADR-049's 2026-12-06 amendment admits an exported instantiation of a public
template whose arguments are all public types. Reading those arguments
through the optional demangler made admission depend on the host: a
demangler that does not know a production returns nothing, and the export
stays unadmitted. Clang's C++20 constrained-parameter encoding
(``_ZN5mylib3sumITkNS_7AddableEiEET_S1_S1_``, ``Tk`` before the argument)
is one GNU ``c++filt`` 2.42 does not read, so the same ``mylib::sum<int>``
was admitted on ELF (g++, no ``Tk``) but not on Mach-O (clang).

:func:`itanium_template_argument_lists` reads the subset the amendment needs
and returns ``None`` for every other form, so an unmodelled export stays
unadmitted rather than guessed:

* the entity name: ``N [K|V|r]* [St] <component>+ E`` or an unscoped
  ``<source-name>``, each component a ``<source-name>``, a substitution, a
  constructor/destructor (``C1``..``D2``) or a two-letter operator name,
  optionally followed by ``I…E``;
* arguments: builtin types, ``<source-name>``, ``N…E`` qualified names,
  ``St``-qualified names, the standard abbreviations (``Ss``, ``Sa``, ...),
  substitutions ``S_``/``S<n>_`` into the table built so far, CV and
  pointer/reference wrappers, nested ``I…E`` argument lists, integer
  literals ``L<type><value>E`` (a user type, such as an enumeration, is
  judged like any argument), and a ``Tk<type>`` constraint (dropped: it names a concept, not
  an argument).

ABI tags, template-parameter references, expressions and function types are
not modelled.
"""

from __future__ import annotations

_BUILTIN = {
    "v": "void",
    "w": "wchar_t",
    "b": "bool",
    "c": "char",
    "a": "signed char",
    "h": "unsigned char",
    "s": "short",
    "t": "unsigned short",
    "i": "int",
    "j": "unsigned int",
    "l": "long",
    "m": "unsigned long",
    "x": "long long",
    "y": "unsigned long long",
    "n": "__int128",
    "o": "unsigned __int128",
    "f": "float",
    "d": "double",
    "e": "long double",
    "g": "__float128",
}
_BUILTIN_D = {
    "Dn": "decltype(nullptr)",
    "Di": "char32_t",
    "Ds": "char16_t",
    "Du": "char8_t",
}
_STD_ABBREVIATIONS = {
    "Sa": "std::allocator",
    "Sb": "std::basic_string",
    "Ss": "std::string",
    "Si": "std::istream",
    "So": "std::ostream",
    "Sd": "std::iostream",
}
_STRUCTORS = frozenset({"C1", "C2", "C3", "D0", "D1", "D2"})
_WRAPPERS = frozenset("KVrPRO")


def _is_operator_code(two: str) -> bool:
    """A plain two-letter ``<operator-name>`` (``cv``/``li``, which carry an
    operand, are not modelled)."""
    return len(two) == 2 and two.isalpha() and two.islower() and two not in ("cv", "li")


class _Unmodelled(Exception):
    """A production this reader does not model."""


class _Reader:
    def __init__(self, s: str) -> None:
        self.s = s
        self.subs: list[str] = []

    def peek(self, i: int, n: int = 1) -> str:
        return self.s[i : i + n]

    def source_name(self, i: int) -> tuple[str, int]:
        j = i
        while j < len(self.s) and self.s[j].isdigit():
            j += 1
        if j == i:
            raise _Unmodelled
        length = int(self.s[i:j])
        name = self.s[j : j + length]
        if len(name) != length or not name:
            raise _Unmodelled
        return name, j + length

    def substitution(self, i: int) -> tuple[str, int]:
        """``S_``/``S<seq-id>_`` or a standard abbreviation at *i*."""
        two = self.peek(i, 2)
        if two in _STD_ABBREVIATIONS:
            return _STD_ABBREVIATIONS[two], i + 2
        end = self.s.find("_", i + 1)
        if end < 0:
            raise _Unmodelled
        seq = self.s[i + 1 : end]
        if seq and not seq.isalnum():
            raise _Unmodelled
        index = 0 if not seq else int(seq, 36) + 1
        if index >= len(self.subs):
            raise _Unmodelled
        return self.subs[index], end + 1

    def args(self, i: int) -> tuple[tuple[str, ...], int]:
        """An ``I…E`` list at *i* (``s[i] == 'I'``): spellings, index after."""
        i += 1
        out: list[str] = []
        while self.peek(i) != "E":
            if i >= len(self.s):
                raise _Unmodelled
            if self.peek(i, 2) == "Tk":
                _, i = self.type(i + 2)  # the constraint names a concept
                continue
            if self.peek(i) == "L":
                typed, i = self.literal(i)
                if typed is not None:
                    out.append(typed)
                continue
            spelled, i = self.type(i)
            out.append(spelled)
        return tuple(out), i + 1

    def literal(self, i: int) -> tuple[str | None, int]:
        """``L<type><value>E`` at *i*: the literal's user type (``None`` for
        a builtin, which names no type to judge) and the index after it."""
        c = self.peek(i + 1)
        if c in _BUILTIN:
            typed, j = None, i + 2
        elif c == "N" or c.isdigit():
            typed, j = self.type(i + 1)
        else:
            raise _Unmodelled
        if self.peek(j) == "n":
            j += 1
        start = j
        while self.peek(j).isdigit():
            j += 1
        if j == start or self.peek(j) != "E":
            raise _Unmodelled
        return typed, j + 1

    def type(self, i: int) -> tuple[str, int]:
        c = self.peek(i)
        if c in _WRAPPERS:
            inner, j = self.type(i + 1)
            self.subs.append(c + inner)  # a qualified/compound type is a candidate
            return inner, j
        if c in _BUILTIN:
            return _BUILTIN[c], i + 1
        if self.peek(i, 2) in _BUILTIN_D:
            return _BUILTIN_D[self.peek(i, 2)], i + 2
        if c == "N":
            name, j, _ = self.nested(i, entity=False)
            return name, j
        if c.isdigit() or (c == "S" and self.peek(i + 1) == "t"):
            if c == "S":
                base, j = self.source_name(i + 2)
                base = "std::" + base
            else:
                base, j = self.source_name(i)
            self.subs.append(base)
            if self.peek(j) == "I":
                _, j = self.args(j)
                self.subs.append(base + "<>")
            return base, j
        if c == "S":
            base, j = self.substitution(i)
            if self.peek(j) == "I":
                _, j = self.args(j)
                self.subs.append(base + "<>")
            return base, j
        raise _Unmodelled

    def nested(self, i: int, *, entity: bool) -> tuple[str, int, list[tuple[str, ...]]]:
        """``N…E`` at *i*: qualified spelling, index after, argument lists."""
        i += 1
        while self.peek(i) in ("K", "V", "r"):
            i += 1
        comps: list[str] = []
        lists: list[tuple[str, ...]] = []
        while self.peek(i) != "E":
            if i >= len(self.s):
                raise _Unmodelled
            two = self.peek(i, 2)
            if two == "St":
                comps.append("std")
                i += 2
                continue
            if entity and two in _STRUCTORS and comps:
                i += 2
            elif self.peek(i) == "S":
                spelled, i = self.substitution(i)
                comps = spelled.split("::")
            elif entity and _is_operator_code(two):
                # an operator's own name (``pl`` = ``operator+``); its
                # template arguments, if any, still follow
                comps.append("{operator}")
                self.subs.append("::".join(comps))
                i += 2
            else:
                name, i = self.source_name(i)
                comps.append(name)
                self.subs.append("::".join(comps))
            if self.peek(i) == "I":
                # the prefix just recorded is also the template prefix
                args, i = self.args(i)
                lists.append(args)
                self.subs.append("::".join(comps) + "<>")
        if not comps:
            raise _Unmodelled
        return "::".join(comps), i + 1, lists

    def entity(self) -> list[tuple[str, ...]]:
        i = 2
        if self.peek(i) == "N":
            _, _, lists = self.nested(i, entity=True)
            return lists
        if self.peek(i, 2) == "St":
            i += 2
        name, i = self.source_name(i)
        self.subs.append(name)
        if self.peek(i) != "I":
            return []
        args, _ = self.args(i)
        return [args]


def itanium_template_argument_lists(symbol: str) -> list[tuple[str, ...]] | None:
    """The argument spellings of every template-argument list in the entity
    name of Itanium *symbol*, outermost first, or ``None`` when the name uses
    a form this reader does not model."""
    if not symbol.startswith("_Z"):
        return None
    try:
        return _Reader(symbol).entity()
    except (_Unmodelled, ValueError):
        return None
