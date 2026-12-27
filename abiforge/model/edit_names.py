"""The names an edit declares, read from the text it changes.

An outcome says something about an edit only when the client uses what the
edit changes: a client that never names it keeps and is accepted whatever the
edit does. ``edited_names`` gives the identifiers of the declarations an edit
rewrites or removes, and of the ones that depend on them, so that
``abiforge.goal`` can require a client to mention one.

This is a reading of the seeds' own small headers, not a C++ parser: a
statement ends at ``;``, ``{`` or ``}``, and every identifier in it that is no
keyword counts as a name.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher

__all__ = ["edited_names", "identifiers", "mentioned_names"]

_COMMENT = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)
_TOKEN = re.compile(r'"[^"]*"|[A-Za-z_]\w*|\d[\w.]*|&&|::|\S')
_KEYWORDS = frozenset(
    """
    alignas asm auto bool char class co_await co_return co_yield concept const consteval constexpr constinit
    decltype default define delete double else endif enum explicit extern false
    final float friend if ifdef ifndef include inline int long mutable namespace
    noexcept nullptr operator override pragma private protected public requires
    return short signed sizeof static static_assert struct template this true
    typedef typename union unsigned using virtual void volatile __attribute__
    __cplusplus visibility packed std T U
    """.split()
)

#: What ends a statement.
_ENDS = frozenset(";{}")
#: The last token of a function's declarator, before its body.
_BEFORE_BODY = frozenset({")", "const", "noexcept", "override"})


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(_COMMENT.sub("", text))


def _is_name(token: str) -> bool:
    return (token[0].isalpha() or token[0] == "_") and token not in _KEYWORDS


def identifiers(text: str) -> frozenset[str]:
    return frozenset(filter(_is_name, _tokens(text)))


def mentioned_names(client: str) -> frozenset[str]:
    """The names *client* takes from elsewhere. A variable of its own is no
    mention of a member with the same name, unless that is accessed too."""
    tokens = _tokens(client)
    own: set[str] = set()
    accessed: set[str] = set()
    for i, token in enumerate(tokens):
        if not _is_name(token):
            continue
        before = tokens[i - 1] if i else ""
        after = tokens[i + 1] if i + 1 < len(tokens) else ""
        if before in (".", "::") or tokens[max(i - 2, 0) : i] == ["-", ">"]:
            accessed.add(token)
        elif after in ("=", ";", "[", "{", ",", ")", "(") and _is_typed(tokens, i):
            own.add(token)
    return identifiers(client) - (own - accessed)


#: Types, and what follows one before the name it declares.
_TYPES = frozenset("bool char short int long signed unsigned float double auto".split())


def _is_typed(tokens: Sequence[str], i: int) -> bool:
    """``T name`` or ``T *name`` starts at the front of a statement or
    parameter; elsewhere ``a * name`` is a product."""
    j = i - 1
    while j >= 0 and tokens[j] in ("*", "&", "&&", "const"):
        j -= 1
    if j < 0 or not (_is_name(tokens[j]) or tokens[j] in _TYPES):
        return False
    if j == i - 1:
        return True
    front = tokens[j - 1] if j else ";"
    return tokens[j] in _TYPES or front in (";", "{", "}", "(", ",", "const")


def _declared(tokens: Sequence[str]) -> frozenset[str]:
    """The names in *tokens* but for those of parameters: ``v`` in ``f(T v)``
    is no name a client can use."""
    out = set()
    depth = 0
    for i, token in enumerate(tokens):
        depth += {"(": 1, ")": -1}.get(token, 0)
        if not _is_name(token):
            continue
        after = tokens[i + 1] if i + 1 < len(tokens) else ""
        typed = i > 0 and (tokens[i - 1][0].isalpha() or tokens[i - 1] in "*&&>")
        if depth <= 0 or after not in (",", ")", "=", "[") or not typed:
            out.add(token)
    return frozenset(out)


@dataclass(frozen=True)
class _Statement:
    """Tokens ``first:last``, inside the declarations *heads* open."""

    first: int
    last: int
    tokens: tuple[str, ...]
    heads: frozenset[str]
    #: It is in a function body: what it names it uses, and declares nothing.
    in_body: bool = False

    @property
    def names(self) -> frozenset[str]:
        return frozenset() if self.in_body else _declared(self.tokens)

    @property
    def types(self) -> frozenset[str]:
        """What it declares that other declarations are written with."""
        if "typedef" in self.tokens:
            return self.names
        tags = {"struct", "class", "union", "enum", "using", "concept"}
        return frozenset(
            name
            for tag, name in zip(self.tokens, self.tokens[1:])
            if tag in tags and _is_name(name)
        )

    @property
    def by_name_only(self) -> bool:
        """A member function no client reaches but by its name: any other
        member is also reached through the class."""
        if self.in_body:
            return False
        indirect = {"virtual", "override", "operator", "private", "typedef", "~"}
        called = {
            name
            for name, after in zip(self.tokens, self.tokens[1:])
            if after == "(" and _is_name(name)
        }
        return bool(called - self.heads) and not indirect & set(self.tokens)


def _statements(tokens: list[str]) -> Iterator[_Statement]:
    heads: list[tuple[frozenset[str], bool]] = []
    first = 0
    for i, token in enumerate([*tokens, ";"]):
        if token not in _ENDS:
            continue
        inner = frozenset(name for head, _ in heads for name in head)
        in_body = any(body for _, body in heads)
        yield _Statement(first, i, tuple(tokens[first:i]), inner, in_body)
        if token == "{":
            head = tokens[first:i]
            body = in_body or bool(head) and head[-1] in _BEFORE_BODY
            heads.append((frozenset() if in_body else _declared(head), body))
        elif token == "}" and heads:
            heads.pop()
        first = i + 1


def _names(old: str, new: str) -> frozenset[str]:
    before, after = _tokens(old), _tokens(new)
    statements = list(_statements(before))
    known = frozenset(name for s in statements for name in s.names)
    out: set[str] = set()
    for tag, i, j, p, q in SequenceMatcher(
        None, before, after, autojunk=False
    ).get_opcodes():
        if tag == "equal":
            continue
        added = after[p:q]
        if tag == "insert" and _ENDS & set(added):
            # A new declaration: what it names of the old text, and the class
            # it is in.
            out |= known & set(added)
            around = next(s for s in statements if i <= s.last)
            out |= around.heads
            continue
        for s in statements:
            if s.first < max(j, i + 1) and i <= s.last and s.tokens:
                out |= s.names if s.by_name_only else s.names | s.heads
    # A type is also used through whatever is declared with it.
    reached: set[str] = set()
    types = {t for s in statements for t in s.types} & out
    while types - reached:
        reached |= types
        for s in statements:
            if s.names & types:
                out |= s.names
        types = {t for s in statements for t in s.types} & out
    return frozenset(out) or known


def edited_names(changes: Iterable[tuple[str, str]]) -> frozenset[str]:
    """The names a client of the ``(old, new)`` texts can use the edit through.

    The declarations an edit changes, or, for one it adds beside them, the
    others of the same text. Empty when the old text declares nothing.
    """
    out: frozenset[str] = frozenset()
    for old, new in changes:
        if old != new:
            out |= _names(old, new)
    return out
