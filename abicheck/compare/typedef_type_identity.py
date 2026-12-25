# SPDX-License-Identifier: Apache-2.0
"""Prove that two C type spellings name the same type through typedefs.

A typedef declares another name for a type, not a new type (C17 6.7.8p3), so
``void *`` and ``handle_t`` under ``typedef void *handle_t;`` give a parameter,
a result or a member one and the same type. The spelling comparison cannot see
that: a pointer slot carries no scalar ABI fact.

A spelling is parsed as a C type name, its typedef names are replaced by what
that side's own snapshot says they name, and the two results are compared as
structures. ``const handle_t`` therefore reads ``void *const``, never
``const void *``.

An attribute on a typedef can make the alias differ from the type it names:
``aligned`` lets the library use aligned moves on a caller's buffer, and
``mode``, ``vector_size``, ``may_alias``, ``address_space`` and
``transparent_union`` change its size, access rules or passing. No header
frontend records all of them. An alias of an object type is therefore a node of
its own, equal only to the same alias of the same type. It is looked through
only where no such attribute can matter: an alias of ``void``, a function or a
record that is only declared; a pointer or scalar alias that is itself the value
of the slot; and the C and POSIX library names, whose meaning a header may not
change.

Every other doubt (an ambiguous or scoped name, a cycle, a name that is both a
tag and an unrelated typedef, template or attribute syntax) gives ``None``: no
proof, and the caller keeps its finding.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, TypeVar

from .typedef_spelling_keys import typedef_spelling_index, typedef_target

if TYPE_CHECKING:
    from ..model.snapshot import AbiSnapshot

#: A type as nested tuples, outermost derivation first:
#: ``("*", cv, pointee)`` and, for a reference, ``"&"`` or ``"&&"``, ``("[]", bound, element)``,
#: ``("()", parameters, variadic, result)``, ``("leaf", cv, name)`` or
#: ``("alias", cv, name, target)``.
CType = tuple[Any, ...]

_TOKEN = re.compile(r"\s*(\.\.\.|[A-Za-z_]\w*|\d+|&&|[*&()\[\],])")
_RESTRICT = frozenset({"restrict", "__restrict", "__restrict__"})
_CV = frozenset({"const", "volatile"})
#: Derivations that store an address: a pointer and the C++ references.
ADDRESSES = frozenset({"*", "&", "&&"})
_TAGS = frozenset({"struct", "union", "enum"})
_ARITHMETIC = frozenset(
    "void char short int long signed unsigned float double _Bool bool "
    "_Complex __int128".split()
)
#: The words that mean one type in every scope.
_KEYWORDS = _ARITHMETIC | _CV | _RESTRICT
#: Specifiers with an operand of their own, outside this grammar.
_OPERATORS = frozenset(
    "_Atomic _BitInt _ExtInt typeof __typeof __typeof__ typeof_unqual decltype".split()
)
#: Typedef names the C and POSIX libraries define (reserved, C17 7.1.3).
_LIBRARY_NAMES = frozenset(
    "size_t ssize_t ptrdiff_t wchar_t wint_t char16_t char32_t intptr_t "
    "uintptr_t intmax_t uintmax_t time_t clock_t off_t off64_t pid_t uid_t "
    "gid_t mode_t dev_t ino_t nlink_t blksize_t blkcnt_t socklen_t "
    "sa_family_t in_addr_t in_port_t suseconds_t useconds_t".split()
) | {
    f"{sign}int{kind}{width}_t"
    for sign in ("", "u")
    for kind in ("", "_least", "_fast")
    for width in (8, 16, 32, 64)
}
_BOOL = frozenset({"bool", "_Bool"})
_NO_CV: frozenset[str] = frozenset()
_MAX_DEPTH = 32
#: Type names parsed for one spelling. A typedef that names another one twice
#: doubles the expansion at each level, so depth alone does not bound it.
_MAX_TYPE_NAMES = 1024
#: Pointer, array and function marks on one path of nested typedefs. It bounds the
#: nesting of the result, which parsing and comparing both follow recursively.
_MAX_DERIVATIONS = 64


_K = TypeVar("_K")
_V = TypeVar("_V")


class Computed(dict[_K, _V]):
    """A table that computes each missing entry once, for one comparison."""

    def __init__(self, compute: Callable[[_K], _V]) -> None:
        super().__init__()
        self._compute = compute

    def __missing__(self, key: _K) -> _V:
        value = self[key] = self._compute(key)
        return value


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


def _expansion(ctype: CType) -> CType:
    """What a chain of aliases names, without the qualifiers on the chain."""
    while ctype[0] == "alias":
        ctype = ctype[3]
    return ctype


def _qualified(ctype: CType, cv: frozenset[str]) -> CType:
    if not cv:
        return ctype
    if _expansion(ctype)[0] in ("*", "leaf"):
        return (ctype[0], ctype[1] | cv, *ctype[2:])
    # A qualified array type qualifies its element, and a qualified function
    # type is undefined. Neither occurs in a slot this proof is asked about.
    raise _Unproven


def _unaliased(ctype: CType) -> CType:
    while ctype[0] == "alias":
        ctype = _qualified(ctype[3], ctype[1])
    return ctype


def _value(ctype: CType) -> CType:
    """A slot's own type. A pointer or scalar is passed and stored as one
    value, so an alias of its type adds nothing there. A record's does."""
    target = _expansion(ctype)
    scalar = target[0] == "leaf" and (
        target[2].split()[0] == "enum" or _ARITHMETIC.issuperset(target[2].split())
    )
    return _unaliased(ctype) if scalar or target[0] == "*" else ctype


def _parameter(ctype: CType) -> CType:
    """The adjusted, unqualified parameter type (C17 6.7.6.3p7-8, p15)."""
    target = _expansion(ctype)
    if target[0] == "[]":
        # The array object is the caller's, and only its address is passed.
        # The alias stays on the element so that its attributes stay visible.
        element = target[2]
        if ctype[0] == "alias":
            element = ("alias", ctype[1], ctype[2], element)
        return ("*", _NO_CV, element)
    if target[0] == "()":
        return ("*", _NO_CV, target)
    ctype = _value(ctype)
    return (ctype[0], _NO_CV, *ctype[2:])


class CTypeNames:
    """One snapshot's typedef and tag names, with a memo per spelling."""

    @classmethod
    def pair(cls, old: AbiSnapshot, new: AbiSnapshot) -> tuple[CTypeNames, CTypeNames]:
        """Both sides' names. A typedef named ``bool`` on either side makes
        that word ambiguous on both: a frontend can print ``_Bool`` as it."""
        sides = cls(old), cls(new)
        ambiguous = any(side._bool_is_a_name for side in sides)
        for side in sides:
            side._bool_is_a_name = ambiguous
        return sides

    def __init__(self, snapshot: AbiSnapshot) -> None:
        self._snapshot = snapshot
        self._index = typedef_spelling_index(snapshot)
        declarations = snapshot.declarations
        self._bool_is_a_name = bool(
            self._index.keys_for("bool") or self._index.keys_for("_Bool")
        )
        self._tags = {e.qualified_name or e.name: "enum" for e in declarations.enums}
        for record in declarations.types:
            name = record.qualified_name or record.name
            self._tags[name] = "union" if record.kind == "union" else "struct"
        # An ``extern "C"`` function in namespace ``m`` writes ``m::o`` as ``o``.
        self._scoped = {tag.rsplit("::", 1)[1] for tag in self._tags if "::" in tag}
        self.type_names_left = 0
        self._derivations = 0
        #: The type each ``(spelling, is a parameter)`` names, or ``None`` when
        #: that is not proven.
        self.types: Computed[tuple[str | None, bool], CType | None] = Computed(
            self._resolve
        )

    def _resolve(self, key: tuple[str | None, bool]) -> CType | None:
        spelling, parameter = key
        if not spelling:
            return None
        self.type_names_left = _MAX_TYPE_NAMES
        self._derivations = 0
        try:
            ctype = self._parse(spelling, ())
            return _parameter(ctype) if parameter else _value(ctype)
        except (_Unproven, IndexError):
            return None

    def _parse(self, spelling: str, open_names: tuple[str, ...]) -> CType:
        if len(open_names) > _MAX_DEPTH:
            raise _Unproven
        tokens = _tokens(spelling)
        outer = self._derivations
        self._derivations += sum(
            token in ADDRESSES or token in ("[", "(") for token in tokens
        )
        if self._derivations > _MAX_DERIVATIONS:
            raise _Unproven
        parser = _Parser(self, tokens, open_names)
        ctype = parser.type_name()
        self._derivations = outer
        if parser.tokens[parser.at] != "":
            raise _Unproven
        return ctype

    def arithmetic(self, words: list[str]) -> CType:
        if self._bool_is_a_name and not _BOOL.isdisjoint(words):
            raise _Unproven
        return ("leaf", _NO_CV, _arithmetic_name(words))

    def tag(self, name: str, keyword: str | None = None) -> CType:
        if name in self._scoped:
            raise _Unproven
        # A name that nothing declares can equal only itself, never a tag.
        return ("leaf", _NO_CV, f"{keyword or self._tags.get(name, '?')} {name}")

    def named(self, name: str, open_names: tuple[str, ...]) -> CType:
        keys = self._index.keys_for(name)
        if name in _OPERATORS:
            raise _Unproven
        if not keys:
            return self.tag(name)
        if len(keys) != 1 or "::" in keys[0] or name in open_names:
            raise _Unproven
        words = typedef_target(self._snapshot, keys[0]).split()
        if words[-1:] == [name] and (len(words) == 1 or words[:-1][0] in _TAGS):
            # ``typedef struct T T;``: the alias and the tag share a name.
            target = self.tag(name, words[0] if len(words) == 2 else None)
        elif name in self._tags:
            # Some frontends omit the tag keyword, so the bare name could be
            # either the tag or this unrelated typedef.
            raise _Unproven
        else:
            target = self._parse(" ".join(words), (*open_names, name))
        if self._transparent(target) or not _LIBRARY_NAMES.isdisjoint(
            (*open_names, name)
        ):
            return target
        return ("alias", _NO_CV, name, target)

    @staticmethod
    def _transparent(target: CType) -> bool:
        """Whether an alias of *target* has no alignment or access to alter."""
        if target[0] == "()":
            return True
        # A record that is only declared can have an aligned alias too, and the
        # library, which defines the record, then relies on that alignment.
        return bool(target[0] == "leaf" and target[2] == "void")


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
        self.names.type_names_left -= 1
        if self.names.type_names_left < 0:
            raise _Unproven
        cv = set(self._qualifiers())
        words: list[str] = []
        tag = ""
        named = False
        while (word := self.tokens[self.at]).isidentifier():
            if word in _CV or word in _RESTRICT:
                cv |= self._qualifiers()
                continue
            if word in _TAGS and not words and not tag:
                tag = word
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
            base = self.names.tag(words[0], tag)
        elif named:
            base = self.names.named(words[0], self.open_names)
        else:
            base = self.names.arithmetic(words)
        return self._declarator(_qualified(base, frozenset(cv)))

    def _declarator(self, base: CType) -> CType:
        while self.tokens[self.at] in ADDRESSES:
            if base[0] in ("&", "&&"):
                raise _Unproven  # nothing derives from a reference
            base = (self._take(), self._qualifiers(), base)
        group: int | None = None
        if self.tokens[self.at] == "(" and (
            self.tokens[self.at + 1] in ADDRESSES or self.tokens[self.at + 1] == "("
        ):
            group = self.at + 1
            self._skip_group()
        base = self._suffixes(base)
        if group is None:
            # Frontends print a pointer to an array as ``long[2]*``. No C type
            # name has a star after a bound, so the postfix form is unambiguous.
            again = self.tokens[self.at] in ADDRESSES
            return self._declarator(base) if again else base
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
            return ("()", parameters, variadic, _value(self._suffixes(base)))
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


def names_no_scope(spelling: str) -> bool:
    """Whether the type is spelled from keywords alone, so that it means the same
    in a namespace, a class or a template as at file scope."""
    words = filter(str.isidentifier, _TOKEN.findall(spelling))
    return _KEYWORDS.issuperset(words)


def pointer_depth(ctype: CType) -> int:
    depth = 0
    while ctype[0] in ("*", "alias"):
        depth += ctype[0] == "*"
        ctype = ctype[-1]
    return depth


def pointer_spellings(before: CType, after: CType) -> tuple[str, str] | None:
    """Both types as text when they are pointers to one named type."""
    texts: list[str] = []
    named: list[CType] = []
    for ctype in (before, after):
        stars = ""
        while ctype[0] == "*":
            stars = "*" + "".join(f" {q}" for q in sorted(ctype[1])) + stars
            ctype = ctype[2]
        if ctype[0] not in ("leaf", "alias") or not stars:
            return None
        named.append(ctype[2:])
        texts.append(" ".join([*sorted(ctype[1]), ctype[2], stars]))
    return (texts[0], texts[1]) if named[0] == named[1] else None
