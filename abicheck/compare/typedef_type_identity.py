# SPDX-License-Identifier: Apache-2.0
"""Prove that two C type spellings name the same type through typedefs.

A typedef declares another name for a type, not a new type (C17 6.7.8p3), so
``void *`` and ``handle_t`` under ``typedef void *handle_t;`` give a parameter,
a result or a member one and the same type. The spelling comparison cannot see
that: a pointer slot carries no scalar ABI fact.

A spelling is parsed as a C type name, its typedef names are replaced by what
that side's own snapshot says they name, and the two results are compared as
structures. ``const handle_t`` therefore reads ``void *const``, never
``const void *``. Every doubt (an ambiguous or scoped name, a cycle, a name
that is both a tag and an unrelated typedef, C++ or attribute syntax) gives
``None``: no proof, and the caller keeps its finding.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from .typedef_spelling_keys import typedef_spelling_index, typedef_target

if TYPE_CHECKING:
    from ..model.snapshot import AbiSnapshot

#: A type as nested tuples, outermost derivation first:
#: ``("*", cv, pointee)``, ``("[]", bound, element)``,
#: ``("()", parameters, variadic, result)`` or ``("leaf", cv, name)``.
CType = tuple[Any, ...]

_TOKEN = re.compile(r"\s*(\.\.\.|[A-Za-z_]\w*|\d+|[*()\[\],])")
_RESTRICT = frozenset({"restrict", "__restrict", "__restrict__"})
_CV = frozenset({"const", "volatile"})
_TAGS = frozenset({"struct", "union", "enum"})
_ARITHMETIC = frozenset(
    "void char short int long signed unsigned float double _Bool bool "
    "_Complex __int128".split()
)
#: Specifiers with an operand of their own, outside this grammar.
_OPERATORS = frozenset(
    "_Atomic _BitInt _ExtInt typeof __typeof __typeof__ typeof_unqual decltype".split()
)
_NO_CV: frozenset[str] = frozenset()
_MAX_DEPTH = 32


class _Unproven(Exception):
    """The spelling is outside the grammar, or a name is not resolved."""


def _tokens(text: str) -> list[str]:
    found: list[str] = []
    position = 0
    text = text.rstrip()
    while position < len(text):
        match = _TOKEN.match(text, position)
        if match is None:
            raise _Unproven
        found.append(match[1])
        position = match.end()
    return found


def _arithmetic_name(words: list[str]) -> str:
    """One name for each set of equivalent specifiers (C17 6.7.2p2)."""
    kept = list(words)
    if len(kept) > 1 and "int" in kept:
        kept.remove("int")
    if "signed" in kept and "char" not in kept:
        kept.remove("signed")
    if "_Bool" in kept:
        kept[kept.index("_Bool")] = "bool"
    return " ".join(sorted(kept)) or "int"


def _qualified(ctype: CType, cv: frozenset[str]) -> CType:
    if not cv:
        return ctype
    if ctype[0] in ("*", "leaf"):
        return (ctype[0], ctype[1] | cv, ctype[2])
    # A qualified array type qualifies its element, and a qualified function
    # type is undefined. Neither occurs in a slot this proof is asked about.
    raise _Unproven


def _parameter(ctype: CType) -> CType:
    """The adjusted, unqualified parameter type (C17 6.7.6.3p7-8, p15)."""
    if ctype[0] == "[]":
        return ("*", _NO_CV, ctype[2])
    if ctype[0] == "()":
        return ("*", _NO_CV, ctype)
    return (ctype[0], _NO_CV, ctype[2])


class CTypeNames:
    """One snapshot's typedef and tag names, with a memo per spelling."""

    def __init__(self, snapshot: AbiSnapshot) -> None:
        self._snapshot = snapshot
        self._index = typedef_spelling_index(snapshot)
        declarations = snapshot.declarations
        self._tag_names = {
            e.qualified_name or e.name
            for group in (declarations.types, declarations.enums)
            for e in group
        }
        self._memo: dict[tuple[str, bool], CType | None] = {}

    def resolve(self, spelling: str | None, *, parameter: bool = False) -> CType | None:
        """The type *spelling* names, or ``None`` when that is not proven."""
        if not spelling:
            return None
        key = (spelling, parameter)
        if key not in self._memo:
            try:
                ctype = self._parse(spelling, ())
                self._memo[key] = _parameter(ctype) if parameter else ctype
            except (_Unproven, IndexError):
                self._memo[key] = None
        return self._memo[key]

    def _parse(self, spelling: str, open_names: tuple[str, ...]) -> CType:
        if len(open_names) > _MAX_DEPTH:
            raise _Unproven
        parser = _Parser(self, _tokens(spelling), open_names)
        ctype = parser.type_name()
        if parser.tokens[parser.at] != "":
            raise _Unproven
        return ctype

    def named(self, name: str, open_names: tuple[str, ...]) -> CType:
        keys = self._index.keys_for(name)
        if name in _OPERATORS:
            raise _Unproven
        if not keys:
            # An undeclared name can equal only itself, never a tag.
            known = name in self._tag_names
            return ("leaf", _NO_CV, name if known else f"?{name}")
        if len(keys) != 1 or "::" in keys[0] or name in open_names:
            raise _Unproven
        target = typedef_target(self._snapshot, keys[0])
        words = target.split()
        if words[-1:] == [name] and (len(words) == 1 or words[:-1][0] in _TAGS):
            # ``typedef struct T T;``: the alias and the tag are one type.
            return ("leaf", _NO_CV, name)
        if name in self._tag_names:
            # Some frontends omit the tag keyword, so the bare name could be
            # either the tag or this unrelated typedef.
            raise _Unproven
        return self._parse(target, (*open_names, name))


class _Parser:
    def __init__(
        self, names: CTypeNames, tokens: list[str], open_names: tuple[str, ...]
    ) -> None:
        self.names = names
        self.tokens = [*tokens, ""]
        self.at = 0
        self.open_names = open_names

    def _take(self, expected: str | None = None) -> str:
        token = self.tokens[self.at]
        if expected is not None and token != expected:
            raise _Unproven
        self.at += 1
        return token

    def _qualifiers(self) -> frozenset[str]:
        found = set()
        while self.tokens[self.at] in _CV or self.tokens[self.at] in _RESTRICT:
            word = self._take()
            # ``restrict`` has a finding of its own and is not part of the
            # identity a frontend records consistently.
            if word in _CV:
                found.add(word)
        return frozenset(found)

    def type_name(self) -> CType:
        cv = set(self._qualifiers())
        words: list[str] = []
        tag = named = False
        while (word := self.tokens[self.at]).isidentifier():
            if word in _CV or word in _RESTRICT:
                cv |= self._qualifiers()
                continue
            if word in _TAGS and not words and not tag:
                tag = True
            elif word in _ARITHMETIC and not tag and not named:
                words.append(word)
            elif not words and not named:
                named = True
                words.append(word)
            else:
                raise _Unproven
            self._take()
        if not words:
            raise _Unproven
        if tag:
            base: CType = ("leaf", _NO_CV, words[0])
        elif named:
            base = self.names.named(words[0], self.open_names)
        else:
            base = ("leaf", _NO_CV, _arithmetic_name(words))
        return self._declarator(_qualified(base, frozenset(cv)))

    def _declarator(self, base: CType) -> CType:
        while self.tokens[self.at] == "*":
            self._take()
            base = ("*", self._qualifiers(), base)
        group: int | None = None
        if self.tokens[self.at] == "(" and self.tokens[self.at + 1] in ("*", "("):
            group = self.at + 1
            self._skip_group()
        base = self._suffixes(base)
        if group is None:
            return base
        end, self.at = self.at, group
        base = self._declarator(base)
        self._take(")")
        self.at = end
        return base

    def _skip_group(self) -> None:
        depth = 0
        while True:
            token = self._take()
            if token == "":
                raise _Unproven
            depth += (token == "(") - (token == ")")
            if depth == 0:
                return

    def _suffixes(self, base: CType) -> CType:
        if self.tokens[self.at] == "[":
            self._take()
            bound = "" if self.tokens[self.at] == "]" else self._take()
            if bound and not bound.isdigit():
                raise _Unproven
            self._take("]")
            return ("[]", bound, self._suffixes(base))
        if self.tokens[self.at] == "(":
            self._take()
            parameters, variadic = self._parameters()
            return ("()", parameters, variadic, self._suffixes(base))
        return base

    def _parameters(self) -> tuple[tuple[CType, ...] | None, bool]:
        """Parameter types; ``None`` for a declarator without a prototype."""
        if self.tokens[self.at] == ")":
            self._take()
            return None, False
        found: list[CType] = []
        while True:
            if self.tokens[self.at] == "...":
                self._take()
                self._take(")")
                return tuple(found), True
            found.append(_parameter(self.type_name()))
            if self._take() == ")":
                break
            if self.tokens[self.at - 1] != ",":
                raise _Unproven
        if found == [("leaf", _NO_CV, "void")]:
            found = []
        return tuple(found), False


def pointer_depth(ctype: CType) -> int:
    depth = 0
    while ctype[0] == "*":
        depth += 1
        ctype = ctype[2]
    return depth


def pointer_spelling(ctype: CType) -> str | None:
    """*ctype* as text when it is only pointers to a named type."""
    stars = ""
    while ctype[0] == "*":
        stars = "*" + "".join(f" {q}" for q in sorted(ctype[1])) + stars
        ctype = ctype[2]
    if ctype[0] != "leaf" or not stars:
        return None
    return " ".join([*sorted(ctype[1]), ctype[2], stars])
