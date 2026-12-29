# SPDX-License-Identifier: Apache-2.0
"""What a public macro expands to, read from a macro inventory's entries.

An inventory maps a macro name to a string: a plain decimal integer, one of the
markers of :mod:`.public_macro_values`, or :func:`encode`'s form of its
definition. :class:`MacroTable` expands an entry through the other macros of
the same inventory ([C11 6.10.3]), the ones a client may not name included.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass

from .execution_cache import request_key
from .execution_cache_scoped import InstanceMemo
from .macro_constants import Constant, evaluate, widths_of
from .public_macro_values import (
    INCLUDED_MACRO_PREFIX,
    NON_INTEGER_VALUES,
    RESERVED_MACRO_PREFIX,
    SHIPPED_MACRO_PREFIX,
    SYSTEM_MACRO_PREFIX,
    UNMODELLED_VALUE,
    WIDTHS_KEY,
)

__all__ = ["Definition", "MacroTable", "Meaning", "decode", "encode", "tokens_of"]

_CONSTANT_MEMO = InstanceMemo("model.macro_constant", "_constant_memo")
_MEANING_MEMO = InstanceMemo("model.macro_meaning", "_meaning_memo")

_TOKEN = re.compile(
    r"""(?P<string>(?:u8|[uUL])?"(?:\\.|[^"\\])*")
    |(?P<char>(?:u8|[uUL])?'(?:\\.|[^'\\])*')
    |(?P<number>\.?\d(?:[eEpP][+-]|['\w.])*)
    |(?P<name>[A-Za-z_]\w*)
    |(?P<punct>%:%:|%:|<%|%>|:>|<:(?!:(?![:>]))|\#\#|\.\.\.|<<=|>>=|->|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\||::|\S)""",
    re.VERBOSE,
)
#: C++ [lex.digraph]: these are the operators under another name.
_OPERATORS = {"%:": "#", "%:%:": "##"}
#: These differ from the token they stand for only in what ``#`` makes of them.
_ALTERNATIVES = {
    "<%": "{",
    "%>": "}",
    "<:": "[",
    ":>": "]",
    "and": "&&",
    "and_eq": "&=",
    "bitand": "&",
    "bitor": "|",
    "compl": "~",
    "not": "!",
    "not_eq": "!=",
    "or": "||",
    "or_eq": "|=",
    "xor": "^",
    "xor_eq": "^=",
}
_DEFINE_TAIL = re.compile(r"\((?P<params>[^()]*)\)(?P<body>.*)")
#: Replacements past this length are recorded as not modelled.
_MAX_LENGTH = 4096
_MAX_TOKENS = 4096


class _Unmodelled(Exception):
    """The text cannot be expanded here."""


def tokens_of(text: str) -> tuple[str, ...]:
    """*text* as preprocessing tokens."""
    return tuple(_OPERATORS.get(m[0], m[0]) for m in _TOKEN.finditer(text))


def _primary(tokens: Iterable[str]) -> tuple[str, ...]:
    return tuple(_ALTERNATIVES.get(t, t) for t in tokens)


@dataclass(frozen=True)
class Definition:
    """One macro: its parameters, or None when it is object-like, and body."""

    params: tuple[str, ...] | None
    body: tuple[str, ...]

    @property
    def variadic(self) -> bool:
        return bool(self.params and self.params[-1].endswith("..."))

    @property
    def fixed(self) -> int:
        """How many arguments a call must pass before any variadic ones."""
        return len(self.params or ()) - self.variadic

    @property
    def parameter_names(self) -> tuple[str, ...]:
        """The names the body reads its arguments by."""
        return tuple(p.removesuffix("...") or "__VA_ARGS__" for p in self.params or ())

    @property
    def names(self) -> str:
        """The one name this object-like macro stands for (``#define open
        open64``), or an empty string."""
        alone = self.params is None and len(self.body) == 1
        return self.body[0] if alone and self.body[0].isidentifier() else ""

    def takes(self, arguments: int) -> bool:
        """Whether an invocation may pass this many arguments."""
        if self.params is None:
            return False
        return self.fixed <= arguments if self.variadic else self.fixed == arguments

    def spelling(self) -> str:
        """The definition for a report."""
        head = "" if self.params is None else f"({', '.join(self.params)}) "
        return head + " ".join(self.body)

    def slotted(self) -> tuple[str, ...]:
        """The body with parameter *i* written ``$i``, so that a renamed
        parameter changes nothing."""
        slots = {name: f"${i}" for i, name in enumerate(self.parameter_names)}
        return tuple(slots.get(t, t) for t in self.body)


def encode(tail: str) -> str:
    """The inventory entry for ``#define NAME<tail>``.

    A function-like macro has its ``(`` right after the name, an object-like
    one a space or nothing. Tokens are joined by one space, so an entry does
    not record how a replacement was spaced.
    """
    if len(tail) > _MAX_LENGTH:
        return UNMODELLED_VALUE
    if not tail.startswith("("):
        return "=" + " ".join(tokens_of(tail))
    match = _DEFINE_TAIL.fullmatch(tail)
    if match is None:
        return UNMODELLED_VALUE
    params = ",".join("".join(p.split()) for p in match["params"].split(","))
    return f"({params})=" + " ".join(tokens_of(match["body"]))


def decode(entry: str) -> Definition | None:
    """The definition *entry* records, or None for a marker."""
    if entry in NON_INTEGER_VALUES:
        return None
    if entry.startswith("="):
        return Definition(None, tokens_of(entry[1:]))
    head, found, body = entry.partition(")=")
    if found and head.startswith("("):
        params = tuple(filter(None, head[1:].split(",")))
        return Definition(params, tokens_of(body))
    return Definition(None, tokens_of(entry))


@dataclass(frozen=True)
class Meaning:
    """All a use of a macro depends on, for a client of any shape.

    Two macros of equal meaning are one macro. ``leaves`` holds the definitions
    the tokens still depend on: a function-like macro whose arguments the client
    writes, or everything a replacement names when it could not be expanded.
    """

    tokens: tuple[str, ...]
    leaves: frozenset[tuple[str, tuple[str, ...]]] = frozenset()


#: A token and the macros it may no longer be replaced by (C11 6.10.3.4p2).
_Token = tuple[str, frozenset[str]]


class MacroTable:
    """The active macros of one header, and those they are written with."""

    def __init__(self, entries: Mapping[str, str]) -> None:
        owners: dict[str, set[str]] = {
            owner: set()
            for owner in (
                "",
                RESERVED_MACRO_PREFIX,
                INCLUDED_MACRO_PREFIX,
                SHIPPED_MACRO_PREFIX,
                SYSTEM_MACRO_PREFIX,
            )
        }
        self._macros: dict[str, Definition] = {}
        for key, entry in entries.items():
            owner, space, name = key.rpartition(" ")
            if owner + space in owners and name.isidentifier():
                if (d := decode(entry)) is not None:
                    self._macros[name] = d
                    owners[owner + space].add(name)
        self._public = frozenset(owners[""] | owners[SHIPPED_MACRO_PREFIX])
        self._included = frozenset(owners[INCLUDED_MACRO_PREFIX])
        self._system = frozenset(owners[SYSTEM_MACRO_PREFIX])
        #: What the target of the parse makes of ``long`` and of a pointer.
        self.widths = widths_of(entries.get(WIDTHS_KEY, ""))

    def get(self, name: str) -> Definition | None:
        """The macro a client may name so; :meth:`context` has the others."""
        return self._macros.get(name) if name in self._public else None

    def context(self, name: str) -> Definition | None:
        """A macro of any owner: this header, or one it includes."""
        return self._macros.get(name)

    def public_names(self) -> frozenset[str]:
        return self._public

    def included_names(self) -> frozenset[str]:
        """Names a client may write that another header defines."""
        return self._included

    def system_names(self) -> frozenset[str]:
        """The recorded macros of system headers."""
        return self._system

    def with_system_of(self, other: MacroTable) -> MacroTable:
        """This table, and what *other* gets from system headers this one does not
        include. A client that used a macro naming one had to include it."""
        lacking = other._system - self._macros.keys()
        if not lacking:
            return self
        out = MacroTable({})
        out._macros = self._macros | {name: other._macros[name] for name in lacking}
        out._public, out._included = self._public, self._included
        out._system = self._system | lacking
        out.widths = self.widths
        return out

    def every_name(self) -> set[str]:
        return set(self._macros)

    def expansion(self, name: str) -> tuple[str, ...]:
        """The tokens a use of *name* gives. A replacement this module cannot
        expand keeps its own tokens."""
        return self.meaning(name).tokens

    def constant(self, name: str, *, cxx: bool) -> Constant | None:
        """The constant a use of *name* is, for the target of the parse."""
        return _CONSTANT_MEMO.get_or_compute(
            self,
            request_key(name=name, cxx=cxx),
            lambda: evaluate(self.expansion(name), cxx=cxx, widths=self.widths),
        )

    def meaning(self, name: str, opaque: Collection[str] = ()) -> Meaning:
        """What a use of *name* stands for. A name in *opaque* stays as it is."""
        hidden = frozenset(opaque)
        return _MEANING_MEMO.get_or_compute(
            self,
            request_key(name=name, opaque=hidden),
            lambda: self._meaning(name, hidden),
        )

    def _meaning(self, name: str, opaque: frozenset[str]) -> Meaning:
        d = self._macros[name]
        body = d.slotted()
        try:
            out = _Expansion(self._macros, opaque).run(d, body, opaque | {name})
        except _Unmodelled:
            return Meaning(_primary(body), self._closure(body, opaque | {name}))
        left = {t for t, hidden in out if t not in hidden}
        spelled = _primary(t for t, _ in out)
        return Meaning(spelled, self._closure(left, opaque | {name}))

    def _closure(
        self, tokens: Collection[str], hidden: frozenset[str]
    ) -> frozenset[tuple[str, tuple[str, ...]]]:
        """The definitions behind every macro name in *tokens*."""
        found: dict[str, tuple[str, ...]] = {}
        todo = list(tokens)
        while todo:
            name = todo.pop()
            d = self._macros.get(name)
            if d is None or name in hidden or name in found:
                continue
            head = "" if d.params is None else f"({d.fixed}{'...' * d.variadic})"
            body = d.slotted()
            found[name] = (head, *_primary(body))
            todo += body
        return frozenset(found.items())


class _Expansion:
    """C11 6.10.3 for one use. The arguments a client writes are ``$i``."""

    def __init__(self, macros: Mapping[str, Definition], opaque: frozenset[str]):
        self.macros = macros
        self.opaque = opaque
        self.steps = 0

    def run(
        self, d: Definition, body: tuple[str, ...], hidden: frozenset[str]
    ) -> list[_Token]:
        if "##" in body or (d.params is not None and "#" in body):
            # What # and ## make of a client's argument is the client's to say.
            if d.params is not None:
                raise _Unmodelled
            body = _pasted(body)
        return self.expand([(t, hidden) for t in body])

    def expand(self, tokens: list[_Token]) -> list[_Token]:
        out: list[_Token] = []
        rest = tokens[::-1]
        while rest:
            token, hidden = rest.pop()
            d = None if token in hidden else self.macros.get(token)
            if d is None or (d.params is not None and not _calls(rest)):
                out.append((token, hidden))
                continue
            self.steps += 1
            if d.params is None:
                body = _pasted(d.body) if "##" in d.body else d.body
                given = [(t, hidden | {token}) for t in body]
            else:
                args, closing = _arguments(rest)
                given = self._called(d, args, (hidden & closing) | {token})
            rest += reversed(given)
            if len(out) + len(rest) > _MAX_TOKENS or self.steps > _MAX_TOKENS:
                raise _Unmodelled
        return out

    def _called(
        self, d: Definition, args: list[list[_Token]], hidden: frozenset[str]
    ) -> list[_Token]:
        """The body of *d* with its arguments in place (6.10.3.1 to .3)."""
        names = d.parameter_names
        if d.variadic:
            extra = args[d.fixed :]
            joined = [t for a in extra for t in [(",", hidden), *a]][1:]
            args = [*args[: d.fixed], joined]
        if names == () and args == [[]]:
            args = []
        if len(args) != len(names) or "__VA_OPT__" in d.body:
            raise _Unmodelled
        by_name = dict(zip(names, args, strict=True))
        out: list[_Token] = []
        at, body = 0, d.body
        while at < len(body):
            token = body[at]
            after = body[at + 1] if at + 1 < len(body) else ""
            if token == "#" and after in by_name:
                out.append((_stringized(by_name[after]), hidden))
                at += 2
            elif token == "##" and out and after:
                right = [t for t, _ in by_name.get(after, [(after, hidden)])]
                if len(right) != 1:
                    raise _Unmodelled
                out[-1] = (_paste(out[-1][0], right[0]), hidden)
                at += 2
            elif token in by_name:
                arg = by_name[token]
                if after == "##":
                    if len(arg) != 1:
                        raise _Unmodelled
                    out.append((arg[0][0], hidden))
                else:
                    out += self.expand(arg)
                at += 1
            else:
                out.append((token, hidden))
                at += 1
        return [(t, h | hidden) for t, h in out]


def _calls(rest: list[_Token]) -> bool:
    return bool(rest) and rest[-1][0] == "("


def _arguments(rest: list[_Token]) -> tuple[list[list[_Token]], frozenset[str]]:
    """The arguments of the call whose ``(`` is next, taken off *rest*, and what
    its ``)`` may not be replaced by."""
    args: list[list[_Token]] = [[]]
    depth = 0
    while rest:
        token, hidden = rest.pop()
        if token == ")" and depth == 1:
            return args, hidden
        if token == "," and depth == 1:
            args.append([])
        elif depth:
            args[-1].append((token, hidden))
        depth += (token == "(") - (token == ")")
    raise _Unmodelled


def _paste(left: str, right: str) -> str:
    """6.10.3.3p3: one token, or nothing this module can say."""
    joined = left + right
    if "$" in joined or _TOKEN.fullmatch(joined) is None:
        raise _Unmodelled
    return joined


def _pasted(body: tuple[str, ...]) -> tuple[str, ...]:
    """An object-like replacement with its ``##`` carried out."""
    out: list[str] = []
    at = 0
    while at < len(body):
        if body[at] == "##":
            if not out or at + 1 == len(body):
                raise _Unmodelled
            out[-1] = _paste(out[-1], body[at + 1])
            at += 1
        else:
            out.append(body[at])
        at += 1
    return tuple(out)


def _stringized(arg: list[_Token]) -> str:
    """6.10.3.2p2. An entry does not say how two tokens were spaced, so only one
    token has a known spelling."""
    if len(arg) > 1 or any("$" in t for t, _ in arg):
        raise _Unmodelled
    text = arg[0][0] if arg else ""
    if text.endswith(('"', "'")):
        text = text.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'
