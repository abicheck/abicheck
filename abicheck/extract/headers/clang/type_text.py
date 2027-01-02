# SPDX-License-Identifier: Apache-2.0
"""Parse a type as Clang prints it into :mod:`abicheck.model.resolved_type`.

The grammar covers a specifier sequence and an abstract declarator
([dcl.name]): qualifiers, names with template arguments, pointers, references,
member pointers, arrays and function types with their qualifiers and calling
convention. The caller supplies the meaning of names. Everything else (an
expression, a vector, an unnamed type) raises
:class:`~abicheck.model.resolved_type.Unresolved`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from ....model.resolved_type import (
    RType,
    Unresolved,
    arithmetic,
    array,
    function,
    leaf,
    member_pointer,
    pointer,
    qualify,
    render,
)
from .trailing_return import trailing_return_arrow_end

__all__ = ["NameLookup", "parse_type", "split_return"]

_TOKEN = re.compile(r"\s*(\.\.\.|::|->|&&|[A-Za-z_]\w*|\d+[uUlL]*|[-+*&()\[\],<>])")
_CV = frozenset({"const", "volatile"})
_IGNORED = frozenset({"restrict", "__restrict", "typename"})
_TAGS = frozenset({"struct", "class", "union", "enum"})
_BUILTIN = frozenset(
    "void bool _Bool char wchar_t char8_t char16_t char32_t short int long "
    "signed unsigned float double __int128 _Float16 __float128 _Complex".split()
)
#: Keywords of C++ that are ordinary names in C, where a header can declare them.
_C_NAMES = frozenset({"bool", "wchar_t", "char8_t", "char16_t", "char32_t"})
_CONVENTIONS = re.compile(r"\s*__attribute__\(\((\w+)\)\)")

_Part = tuple[str, "tuple[str, ...] | None"]


class NameLookup:
    """What the parser asks of the AST index that owns the names."""

    def name(self, parts: list[_Part], scope: Any, tag: bool, rooted: bool) -> RType:
        raise NotImplementedError

    def declared_alias(self, word: str, scope: Any) -> RType | None:
        """The type of the header's own alias *word*, or None without one."""
        raise NotImplementedError

    def value_type(self, name: str, scope: Any, called: bool) -> RType:
        raise NotImplementedError

    def macro_attribute(self, name: str) -> str:
        raise NotImplementedError

    def argument_type(self, text: str) -> RType:
        raise NotImplementedError

    def argument_text(self, rtype: RType) -> str:
        raise NotImplementedError

    def is_default(self, convention: str) -> bool:
        raise NotImplementedError


def split_return(info: Any) -> dict[str, str] | None:
    """The result part of a function's ``type`` object."""
    if not isinstance(info, dict):
        return None
    out = {}
    for key in ("qualType", "desugaredQualType"):
        text = info.get(key)
        if isinstance(text, str) and (part := _result_text(text)) is not None:
            out[key] = part
    return out if "qualType" in out else None


#: What opens a declarator group, against a parameter list.
_GROUP = re.compile(r"\(\s*(?:(?:[A-Za-z_]\w*::)+\s*\*|[*&(])")
_POINTER_PART = re.compile(r"\s*(?:(?:[A-Za-z_]\w*::)*[*&]+\s*(?:const|volatile)?\s*)+")


def _closing(text: str, start: int) -> int:
    depth = 0
    for i in range(start, len(text)):
        depth += (text[i] == "(") - (text[i] == ")")
        if depth == 0:
            return i
    return len(text)


def _without_parameters(declarator: str) -> str | None:
    """``*(int)``, the function's own declarator inside its result's, without
    the parameter list: ``*``."""
    prefix = _POINTER_PART.match(declarator)
    start = 0 if prefix is None else prefix.end()
    if declarator[start : start + 1] != "(":
        return None
    if _GROUP.match(declarator, start) is None:
        return declarator[:start]
    end = _closing(declarator, start)
    inner = _without_parameters(declarator[start + 1 : end])
    if inner is None:
        return None
    return f"{declarator[:start]}({inner}){declarator[end + 1 :]}"


def _result_text(text: str) -> str | None:
    arrow = trailing_return_arrow_end(text)
    if arrow is not None:
        return text[arrow:].strip()
    # The first group is the parameter list, or the declarator of a result
    # that is a pointer to a function or an array and wraps it.
    depth = angle = 0
    for i, ch in enumerate(text):
        if ch == "<" and depth == 0:
            angle += 1
        elif ch == ">" and depth == 0:
            angle -= 1
        elif ch == "(" and angle == 0:
            if depth == 0:
                head = text[:i].rstrip()
                if head.endswith(("decltype", "typeof", "__attribute__", "_Atomic")):
                    depth += 1
                    continue
                if _GROUP.match(text, i) is None:
                    return head
                end = _closing(text, i)
                inner = _without_parameters(text[i + 1 : end])
                return None if inner is None else f"{head} ({inner}){text[end + 1 :]}"
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
    return None


def parse_type(
    text: str,
    scope: Any,
    names: NameLookup,
    *,
    bindings: Mapping[str, str] | None = None,
) -> RType:
    parser = _Parser(text, scope, names, bindings or {})
    rtype = parser.type_name()
    if parser.peek():
        raise Unresolved
    return rtype


class _Parser:
    def __init__(
        self, text: str, scope: Any, names: NameLookup, bindings: Mapping[str, str]
    ) -> None:
        self.tokens = _tokens(text)
        self.at = 0
        self.scope = scope
        self.names = names
        self.bindings = bindings
        self.macros: list[str] = []

    def peek(self, ahead: int = 0) -> str:
        index = self.at + ahead
        return self.tokens[index] if index < len(self.tokens) else ""

    def take(self, expected: str | None = None) -> str:
        token = self.peek()
        if not token or (expected is not None and token != expected):
            raise Unresolved
        self.at += 1
        return token

    def type_name(self) -> RType:
        cv: list[str] = []
        words: list[str] = []
        base: RType | None = None
        tag = False
        macros: list[str] = []
        while token := self.peek():
            if token in _CV:
                cv.append(self.take())
            elif token in _IGNORED:
                self.take()
            elif token in _TAGS:
                self.take()
                tag = True
            elif token in _BUILTIN and base is None:
                words.append(self.take())
                if token in _C_NAMES and len(words) == 1:
                    base = self.names.declared_alias(token, self.scope)
            elif base is None and not words and token == "decltype":
                base = self._decltype()
            elif base is None and not words and self._is_macro():
                macros.append(self.take())
            elif base is None and not words and (_word(token) or token == "::"):
                base = self._named(tag)
            else:
                break
        if base is None:
            base = arithmetic(" ".join(words)) if words else None
            if base is None:
                raise Unresolved
        self.macros, outer = macros, self.macros
        rtype = self._declarator(qualify(base, *cv))
        if self.macros:
            raise Unresolved  # the convention found no function type
        self.macros = outer
        return rtype

    def _decltype(self) -> RType:
        """A name, a nullary call or the C++ null pointer literal."""
        self.take("decltype")
        self.take("(")
        name = self.take()
        if not _word(name) or name in self.bindings:
            raise Unresolved
        called = self.peek() == "("
        if called:
            self.take("(")
            self.take(")")
        self.take(")")
        if name == "nullptr" and not called:
            # [dcl.type.decltype]: the prvalue's type. This is the spelling
            # Clang gives the builtin node inside a callback typedef.
            return leaf("std::nullptr_t")
        return self.names.value_type(name, self.scope, called)

    def _is_macro(self) -> bool:
        """``CB int (*)(int)``: a name directly before the rest of the type."""
        following = self.peek(1)
        return _word(self.peek()) and (
            _word(following) and following not in _CV and following not in _IGNORED
        )

    def _named(self, tag: bool) -> RType:
        rooted = self.peek() == "::"
        if rooted:
            self.take()
        parts: list[_Part] = []
        while True:
            word = self.take()
            if not _word(word):
                raise Unresolved
            args = self._arguments() if self.peek() == "<" else None
            parts.append((word, args))
            if self.peek() == "::" and self.peek(1) != "*":
                self.take()
                if self.peek() == "template":
                    self.take()
                continue
            break
        if len(parts) == 1 and not rooted and parts[0][1] is None:
            bound = self.bindings.get(parts[0][0])
            if bound is not None:
                return self.names.argument_type(bound)
        elif parts[0][0] in self.bindings:
            raise Unresolved
        return self.names.name(parts, self.scope, tag, rooted)

    def _arguments(self) -> tuple[str, ...]:
        self.take("<")
        found: list[str] = []
        while self.peek() != ">":
            found.append(self._argument())
            if self.peek() == ",":
                self.take()
            elif self.peek() != ">":
                raise Unresolved
        self.take(">")
        return tuple(found)

    def _argument(self) -> str:
        if self.peek()[:1].isdigit() and self.peek(1) in ("+", "-", "*"):
            return self._sum()
        token, following = self.peek(), self.peek(1)
        if following in (",", ">"):
            if token in ("true", "false"):
                self.take()
                return str(int(token == "true"))
            if token[:1].isdigit():
                return self.take().rstrip("uUlL")
            if token in self.bindings:
                self.take()
                return self.bindings[token]
        if token == "-" and following.isdigit():
            self.take()
            return "-" + self.take()
        inner = self.macros
        self.macros = []
        rtype = self.type_name()
        self.macros = inner
        return self.names.argument_text(rtype)

    def _sum(self) -> str:
        """An argument written as arithmetic on integer literals."""
        total, sign = 0, 1
        while True:
            product = self._literal()
            while self.peek() == "*":
                self.take()
                product *= self._literal()
            total += sign * product
            if self.peek() not in ("+", "-"):
                return str(total)
            sign = 1 if self.take() == "+" else -1

    def _literal(self) -> int:
        token = self.take()
        if not token.isdigit():
            raise Unresolved  # a suffix can change the arithmetic
        return int(token)

    # -- declarators --------------------------------------------------------

    def _declarator(self, base: RType) -> RType:
        base = self._pointers(base)
        group: int | None = None
        if self.peek() == "(" and self._opens_group():
            group = self.at + 1
            self._skip_group()
        base = self._suffixes(base)
        if group is None:
            return base
        end, self.at = self.at, group
        base = self._declarator(base)
        self.take(")")
        self.at = end
        return base

    def _pointers(self, base: RType) -> RType:
        while True:
            token = self.peek()
            if token in ("*", "&", "&&"):
                self.take()
                base = pointer(base, token)
            elif self._starts_member_pointer():
                owner = self._named(False)
                self.take("::")
                self.take("*")
                base = member_pointer(render(owner), base)
            else:
                return base
            while self.peek() in _CV or self.peek() in _IGNORED:
                word = self.take()
                if word in _CV:
                    base = qualify(base, word)

    def _starts_member_pointer(self) -> bool:
        i = self.at
        if i < len(self.tokens) and self.tokens[i] == "::":
            i += 1
        depth = 0
        while i < len(self.tokens):
            token = self.tokens[i]
            if token == "<":
                depth += 1
            elif token == ">":
                depth -= 1
            elif depth == 0 and token == "::":
                if self.tokens[i + 1 : i + 2] == ["*"]:
                    return True
            elif depth == 0 and not _word(token):
                return False
            i += 1
        return False

    def _opens_group(self) -> bool:
        self.at += 1
        try:
            return self.peek() in ("*", "&", "&&", "(") or self._starts_member_pointer()
        finally:
            self.at -= 1

    def _skip_group(self) -> None:
        depth = 0
        while True:
            token = self.take()
            depth += (token == "(") - (token == ")")
            if depth == 0:
                return

    def _suffixes(self, base: RType) -> RType:
        if self.peek() == "[":
            self.take()
            bound = "" if self.peek() == "]" else self.take()
            if bound and not bound.isdigit():
                raise Unresolved
            self.take("]")
            return array(self._suffixes(base), bound)
        if self.peek() == "(":
            return self._function(base)
        return base

    def _function(self, returned: RType) -> RType:
        self.take("(")
        parameters: list[RType] = []
        variadic = False
        while self.peek() != ")":
            if self.peek() == "...":
                self.take()
                variadic = True
                break
            outer, self.macros = self.macros, []
            parameters.append(self.type_name())
            self.macros = outer
            if self.peek() == ",":
                self.take()
            elif self.peek() != ")":
                raise Unresolved
        self.take(")")
        if [p[2:] for p in parameters] == [("void",)] and not parameters[0][1]:
            parameters = []
        suffix, convention, stated = "", "", False
        while (token := self.peek()) in (*_CV, "&", "&&", "noexcept") or token[
            :1
        ] == "@":
            self.take()
            if token[0] == "@":
                stated = True
                convention = "" if self.names.is_default(token[1:]) else token[1:]
            else:
                suffix += f" {token}"
        if not stated:
            # Clang prints the macro alone where it wrote the declarator.
            for macro in self.macros:
                convention = self.names.macro_attribute(macro) or convention
        self.macros = []
        if self.peek() == "->":
            raise Unresolved
        if convention:
            suffix += f" __attribute__(({convention}))"
        return function(returned, parameters, variadic, suffix)


def _word(token: str) -> bool:
    return token[:1].isalpha() or token[:1] == "_"


def _tokens(text: str) -> list[str]:
    found: list[str] = []
    position = 0
    text = text.rstrip()
    while position < len(text):
        attribute = _CONVENTIONS.match(text, position)
        if attribute is not None:
            # One token for the whole attribute, valid behind a parameter list.
            found.append("@" + attribute[1])
            position = attribute.end()
            continue
        match = _TOKEN.match(text, position)
        if match is None:
            raise Unresolved
        found.append(match[1])
        position = match.end()
    return found
