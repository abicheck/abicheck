# SPDX-License-Identifier: Apache-2.0
"""What a public macro expands to, read from a macro inventory's entries.

An inventory maps a macro name to a string: a plain decimal integer, one of the
markers of :mod:`.public_macro_values`, or :func:`encode`'s form of its
definition. :class:`MacroTable` expands an entry through the other macros of
the same inventory, and :func:`evaluate` gives an expansion that is a constant
expression its value and type ([C11 6.4.4, 6.6]). Everything else stays text.
"""

from __future__ import annotations

import re
import struct
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from .public_macro_values import NON_INTEGER_VALUES, UNMODELLED_VALUE

__all__ = [
    "Constant",
    "Definition",
    "MacroTable",
    "decode",
    "encode",
    "evaluate",
    "only_decorates",
]

_TOKEN = re.compile(
    r"""(?P<string>(?:u8|[uUL])?"(?:\\.|[^"\\])*")
    |(?P<char>(?:u8|[uUL])?'(?:\\.|[^'\\])*')
    |(?P<number>\.?\d(?:[eEpP][+-]|['\w.])*)
    |(?P<name>[A-Za-z_]\w*)
    |(?P<punct>\#\#|\.\.\.|<<=|>>=|->|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\||::|\S)""",
    re.VERBOSE,
)
_DEFINE_TAIL = re.compile(r"\((?P<params>[^()]*)\)(?P<body>.*)")
#: Replacements past this length are recorded as not modelled.
_MAX_LENGTH = 4096
_MAX_TOKENS = 4096


class _Unmodelled(Exception):
    """The text cannot be expanded or evaluated here."""


def _tokens(text: str) -> tuple[str, ...]:
    return tuple(m[0] for m in _TOKEN.finditer(text))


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
    def names_one(self) -> bool:
        """``#define open open64``: a call of it is a call of what it names."""
        return (
            self.params is None and len(self.body) == 1 and self.body[0].isidentifier()
        )

    def spelling(self) -> str:
        """The definition for a report."""
        head = "" if self.params is None else f"({', '.join(self.params)}) "
        return head + " ".join(self.body)


def encode(tail: str) -> str:
    """The inventory entry for ``#define NAME<tail>``.

    A function-like macro has its ``(`` right after the name, an object-like
    one a space or nothing. Tokens are joined by one space, so an entry does
    not record how a replacement was spaced.
    """
    if len(tail) > _MAX_LENGTH:
        return UNMODELLED_VALUE
    if not tail.startswith("("):
        return "=" + " ".join(_tokens(tail))
    match = _DEFINE_TAIL.fullmatch(tail)
    if match is None:
        return UNMODELLED_VALUE
    params = ",".join("".join(p.split()) for p in match["params"].split(","))
    return f"({params})=" + " ".join(_tokens(match["body"]))


def decode(entry: str) -> Definition | None:
    """The definition *entry* records, or None for a marker."""
    if entry in NON_INTEGER_VALUES:
        return None
    if entry.startswith("="):
        return Definition(None, _tokens(entry[1:]))
    head, found, body = entry.partition(")=")
    if found and head.startswith("("):
        params = tuple(filter(None, head[1:].split(",")))
        return Definition(params, _tokens(body))
    return Definition(None, _tokens(entry))


class MacroTable:
    """The active macros of one header."""

    def __init__(self, entries: Mapping[str, str]) -> None:
        self._macros = {
            name: d
            for name, entry in entries.items()
            if name.isidentifier() and (d := decode(entry)) is not None
        }

    def get(self, name: str) -> Definition | None:
        return self._macros.get(name)

    def expansion(self, name: str) -> tuple[str, ...]:
        """The tokens a use of *name* gives. Parameter *i* reads ``$i``, so a
        renamed parameter changes nothing. A replacement this module cannot
        expand keeps its own tokens."""
        d = self._macros[name]
        slots = {
            p.removesuffix("...") or "__VA_ARGS__": f"${i}"
            for i, p in enumerate(d.params or ())
        }
        body = tuple(slots.get(t, t) for t in d.body)
        try:
            return self._expand(body, frozenset({name}))
        except (_Unmodelled, RecursionError):
            return body

    def _expand(self, body: tuple[str, ...], hidden: frozenset[str]) -> tuple[str, ...]:
        out: list[str] = []
        at = 0
        while at < len(body):
            token = body[at]
            at += 1
            macro = None if token in hidden else self._macros.get(token)
            if macro is None:
                out.append(token)
                continue
            if macro.params is None:
                out += self._expand(macro.body, hidden | {token})
            elif at < len(body) and body[at] == "(":
                args, at = _arguments(body, at)
                called = _substitute(macro, args)
                out += self._expand(called, hidden | {token})
            else:
                out.append(token)
            if len(out) > _MAX_TOKENS:
                raise _Unmodelled
        return tuple(out)


def _arguments(body: tuple[str, ...], at: int) -> tuple[list[tuple[str, ...]], int]:
    """The arguments of the call whose ``(`` is at *at*, and where it ends."""
    args: list[tuple[str, ...]] = []
    depth, start = 0, at + 1
    for i in range(at, len(body)):
        token = body[i]
        if token == "(":
            depth += 1
        elif token == ")":
            depth -= 1
            if depth == 0:
                return [*args, body[start:i]], i + 1
        elif token == "," and depth == 1:
            args.append(body[start:i])
            start = i + 1
    raise _Unmodelled


def _substitute(macro: Definition, args: list[tuple[str, ...]]) -> tuple[str, ...]:
    if macro.variadic or "#" in macro.body or "##" in macro.body:
        raise _Unmodelled
    if macro.params == () and args == [()]:
        args = []
    if len(args) != len(macro.params or ()):
        raise _Unmodelled
    by_name = dict(zip(macro.params or (), args, strict=True))
    out: list[str] = []
    for token in macro.body:
        out += by_name.get(token, (token,))
    return tuple(out)


# --- decorations --------------------------------------------------------------

_DECORATION_WORDS = frozenset(
    "extern static inline __inline __inline__ __forceinline __extension__ _Noreturn "
    "noexcept restrict __restrict __restrict__ __cdecl __stdcall __fastcall "
    "__vectorcall __thiscall { }".split()
)
_DECORATION_CALLS = frozenset(
    "__attribute__ __attribute __declspec _Pragma __pragma throw noexcept".split()
)


def only_decorates(tokens: tuple[str, ...]) -> bool:
    """Whether *tokens* are only specifiers and attributes of a declaration.

    ``API_EXPORT`` or ``API_BEGIN_DECLS`` has no value a client could read. What
    it does shows on the declarations it stands on, and they are compared.
    """
    at = 0
    while at < len(tokens):
        token = tokens[at]
        follows = tokens[at + 1] if at + 1 < len(tokens) else ""
        if (token in _DECORATION_CALLS and follows == "(") or (token, follows) == (
            "[",
            "[",
        ):
            try:
                at = _closing(tokens, at + (follows == "("))
            except _Unmodelled:
                return False
        elif token == "extern" and follows.startswith('"'):
            at += 2
        elif token in _DECORATION_WORDS:
            at += 1
        else:
            return False
    return True


def _closing(tokens: tuple[str, ...], at: int) -> int:
    depth = 0
    for i in range(at, len(tokens)):
        depth += (tokens[i] in "([") - (tokens[i] in ")]")
        if depth == 0:
            return i + 1
    raise _Unmodelled


# --- constant expressions -----------------------------------------------------


@dataclass(frozen=True)
class Constant:
    """A value and the name of its type."""

    type: str
    value: int | float | str

    def spelling(self) -> str:
        return f'"{self.value}"' if isinstance(self.value, str) else str(self.value)


@dataclass(frozen=True)
class _Int:
    rank: int  # 0 int, 1 long, 2 long long
    unsigned: bool
    value: int
    narrow: str = ""  # The type of a cast to one below int, until it promotes.


#: LP64. Both sides of a comparison are read alike, so a target with another
#: ``long`` gets the same answer unless a value sits between the two widths.
_BITS = (32, 64, 64)
_RANKS = ("int", "long", "long long")
_INTEGER = re.compile(
    r"(0[xX][0-9a-fA-F]+|0[bB][01]+|0[0-7]*|[1-9]\d*)"
    r"(?:([uU])(ll|LL|[lL])?|(ll|LL|[lL])([uU])?)?"
)
_FLOATING = re.compile(
    r"((?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?|\d+[eE][+-]?\d+)([fFlL]?)"
)
_TYPE_WORDS = frozenset("signed unsigned char short int long".split())
_FIXED_TYPES = {
    "size_t": (64, True),
    "ptrdiff_t": (64, False),
    "ssize_t": (64, False),
    **{f"uint{n}_t": (n, True) for n in (8, 16, 32, 64)},
    **{f"int{n}_t": (n, False) for n in (8, 16, 32, 64)},
}
_BINARY = (
    ("||",),
    ("&&",),
    ("|",),
    ("^",),
    ("&",),
    ("==", "!="),
    ("<", ">", "<=", ">="),
    ("<<", ">>"),
    ("+", "-"),
    ("*", "/", "%"),
)
_ESCAPES = dict(zip("abfnrtv\\'\"?0", "\a\b\f\n\r\t\v\\'\"?\0", strict=True))
_ESCAPE = re.compile(r"\\(x[0-9a-fA-F]+|[0-7]{1,3}|.)")


def evaluate(tokens: tuple[str, ...], *, cxx: bool) -> Constant | None:
    """The constant *tokens* are, or None when they are no constant expression
    of literals. ``'a'`` is an ``int`` in C and a ``char`` in C++."""
    while len(tokens) > 2 and tokens[0] == "(" and _closing_or(tokens) == len(tokens):
        tokens = tokens[1:-1]
    if not tokens:
        return None
    if all(t.endswith('"') for t in tokens):
        return _string(tokens)
    if (floating := _floating(tokens)) is not None:
        return floating
    if cxx and len(tokens) == 1 and tokens[0].startswith("'"):
        value = _character(tokens[0])
        return None if value is None else Constant("char", value)
    try:
        parser = _Parser(tokens)
        result = parser.conditional()
    except (_Unmodelled, RecursionError, ZeroDivisionError):
        return None
    if parser.at != len(tokens):
        return None
    sign = "unsigned " if result.unsigned else ""
    return Constant(result.narrow or sign + _RANKS[result.rank], result.value)


def _closing_or(tokens: tuple[str, ...]) -> int:
    try:
        return _closing(tokens, 0)
    except _Unmodelled:
        return -1


def _unescape(text: str) -> str:
    def one(m: re.Match[str]) -> str:
        code = m[1]
        if code[0] == "x" and len(code) > 1:
            return chr(int(code[1:], 16) & 0xFF)
        if code[0] in "01234567":
            return chr(int(code, 8) & 0xFF)
        return _ESCAPES.get(code, m[0])

    return _ESCAPE.sub(one, text)


def _string(tokens: tuple[str, ...]) -> Constant:
    """Adjacent literals are one literal, of the one prefix that is not empty."""
    prefixes = {t[: t.index('"')] for t in tokens} - {""}
    value = "".join(_unescape(t[t.index('"') + 1 : -1]) for t in tokens)
    return Constant("".join(sorted(prefixes)) + "string", value)


def _floating(tokens: tuple[str, ...]) -> Constant | None:
    sign, tokens = (-1, tokens[1:]) if tokens[0] == "-" else (1, tokens)
    match = _FLOATING.fullmatch(tokens[0]) if len(tokens) == 1 else None
    if match is None:
        return None
    suffix = match[2].lower()
    if suffix == "l":
        # Two spellings of one long double may differ here; none is dropped.
        return Constant("long double", match[1] if sign > 0 else "-" + match[1])
    value = sign * float(match[1])
    if suffix == "f":
        try:
            value = struct.unpack("f", struct.pack("f", value))[0]
        except OverflowError:
            return None
        return Constant("float", value)
    return Constant("double", value)


def _character(token: str) -> int | None:
    text = _unescape(token[1:-1]) if token.startswith("'") else ""
    if len(text) != 1:
        return None
    code = ord(text)
    return code - 256 if 127 < code < 256 else code


def _fit(value: int, rank: int, unsigned: bool) -> _Int:
    bits = _BITS[rank]
    if unsigned:
        return _Int(rank, True, value % (1 << bits))
    if not -(1 << (bits - 1)) <= value < 1 << (bits - 1):
        raise _Unmodelled  # Signed overflow has no value.
    return _Int(rank, False, value)


def _literal(token: str) -> _Int:
    match = _INTEGER.fullmatch(token.replace("'", ""))
    if match is None:
        raise _Unmodelled
    digits = match[1].lower()
    octal = len(digits) > 1 and digits.isdigit() and digits[0] == "0"
    value = int(digits, 8 if octal else 0)
    unsigned = bool(match[2] or match[5])
    length = len(match[3] or match[4] or "")
    # C11 6.4.4.1p5: the first type of the list that holds the value. Only a
    # literal that is not decimal may become unsigned without a suffix.
    for rank in range(length, 3):
        if not unsigned and value < 1 << (_BITS[rank] - 1):
            return _Int(rank, False, value)
        if (unsigned or digits[0] == "0") and value < 1 << _BITS[rank]:
            return _Int(rank, True, value)
    raise _Unmodelled


class _Parser:
    """The integer constant expressions of C, by precedence climbing."""

    def __init__(self, tokens: tuple[str, ...]) -> None:
        self.tokens = tokens
        self.at = 0

    def _next(self) -> str:
        return self.tokens[self.at] if self.at < len(self.tokens) else ""

    def _take(self, *wanted: str) -> str:
        token = self._next()
        if token not in wanted:
            return ""
        self.at += 1
        return token

    def _expect(self, token: str) -> None:
        if not self._take(token):
            raise _Unmodelled

    def conditional(self) -> _Int:
        test = self._binary(0)
        if not self._take("?"):
            return test
        yes = self.conditional()
        self._expect(":")
        no = self.conditional()
        rank, unsigned = _common(yes, no)
        return _fit((yes if test.value else no).value, rank, unsigned)

    def _binary(self, level: int) -> _Int:
        if level == len(_BINARY):
            return self._unary()
        left = self._binary(level + 1)
        while op := self._take(*_BINARY[level]):
            left = _apply(op, left, self._binary(level + 1))
        return left

    def _unary(self) -> _Int:
        if op := self._take("+", "-", "~", "!"):
            x = self._unary()
            if op == "!":
                return _Int(0, False, int(not x.value))
            value = {"+": x.value, "-": -x.value, "~": ~x.value}[op]
            return _fit(value, x.rank, x.unsigned)
        if self._take("("):
            target = self._cast()
            if target is not None:
                return _convert(self._unary(), *target)
            inner = self.conditional()
            self._expect(")")
            return inner
        token = self._next()
        self.at += 1
        if token.startswith("'"):
            code = _character(token)
            if code is None:
                raise _Unmodelled
            return _Int(0, False, code)
        if not token[:1].isdigit():
            raise _Unmodelled
        return _literal(token)

    def _cast(self) -> tuple[int, bool] | None:
        """``(bits, unsigned)`` of a parenthesized type name, consumed."""
        start = self.at
        words: list[str] = []
        while self._next() in _TYPE_WORDS or self._next() in _FIXED_TYPES:
            words.append(self._next())
            self.at += 1
        if not words or not self._take(")"):
            self.at = start
            return None
        if words[0] in _FIXED_TYPES:
            if len(words) > 1:
                raise _Unmodelled
            return _FIXED_TYPES[words[0]]
        bits = 8 if "char" in words else 16 if "short" in words else 32
        return (64 if "long" in words else bits), "unsigned" in words


def _convert(x: _Int, bits: int, unsigned: bool) -> _Int:
    value = x.value % (1 << bits)
    if not unsigned and value >= 1 << (bits - 1):
        value -= 1 << bits
    # A narrower type promotes to int in every operator (C11 6.3.1.1p2).
    sign = "unsigned" if unsigned else "signed"
    narrow = f"{sign} {bits}-bit" if bits < 32 else ""
    return _Int(1 if bits == 64 else 0, unsigned and bits >= 32, value, narrow)


def _common(a: _Int, b: _Int) -> tuple[int, bool]:
    """The usual arithmetic conversions (C11 6.3.1.8)."""
    if a.rank == b.rank:
        return a.rank, a.unsigned or b.unsigned
    high, low = (a, b) if a.rank > b.rank else (b, a)
    widens = _BITS[high.rank] > _BITS[low.rank]
    return high.rank, high.unsigned or (low.unsigned and not widens)


def _apply(op: str, a: _Int, b: _Int) -> _Int:
    if op in ("&&", "||"):
        both = a.value and b.value if op == "&&" else a.value or b.value
        return _Int(0, False, int(bool(both)))
    if op in ("<<", ">>"):
        if not 0 <= b.value < _BITS[a.rank] or (op == "<<" and a.value < 0):
            raise _Unmodelled
        value = a.value << b.value if op == "<<" else a.value >> b.value
        return _fit(value, a.rank, a.unsigned)
    rank, unsigned = _common(a, b)
    x, y = (_convert(v, _BITS[rank], unsigned).value for v in (a, b))
    if op in _COMPARE:
        return _Int(0, False, int(_COMPARE[op](x, y)))
    return _fit(_ARITHMETIC[op](x, y), rank, unsigned)


def _quotient(x: int, y: int) -> int:
    q = abs(x) // abs(y)
    return q if (x < 0) == (y < 0) else -q


_COMPARE: dict[str, Callable[[int, int], bool]] = {
    "==": lambda x, y: x == y,
    "!=": lambda x, y: x != y,
    "<": lambda x, y: x < y,
    ">": lambda x, y: x > y,
    "<=": lambda x, y: x <= y,
    ">=": lambda x, y: x >= y,
}
_ARITHMETIC: dict[str, Callable[[int, int], int]] = {
    "+": lambda x, y: x + y,
    "-": lambda x, y: x - y,
    "*": lambda x, y: x * y,
    "/": _quotient,
    "%": lambda x, y: x - y * _quotient(x, y),
    "&": lambda x, y: x & y,
    "^": lambda x, y: x ^ y,
    "|": lambda x, y: x | y,
}
