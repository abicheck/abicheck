# SPDX-License-Identifier: Apache-2.0
"""The constant a macro expansion is: its value and type ([C11 6.4.4, 6.6]).

:func:`evaluate` reads literals and the operators between them. Everything else,
a name included, is no constant here.
"""

from __future__ import annotations

import re
import struct
from collections.abc import Callable
from dataclasses import dataclass, replace

__all__ = ["LP64", "Constant", "Widths", "evaluate", "lost_use", "widths_of"]


class _Unmodelled(Exception):
    """The text cannot be evaluated here."""


@dataclass(frozen=True)
class Constant:
    """A value and the name of its type, and where the text can stand."""

    type: str
    value: int | float | str
    #: What ``#if`` reads, where every integer is as wide as ``intmax_t``. None
    #: when it reads nothing: a cast, a floating constant or a string.
    in_if: int | None = None
    #: An operator beside the use applies to the whole text, not to a part.
    closed: bool = True
    #: A string literal that a client can write another one next to.
    joins: bool = False

    def spelling(self) -> str:
        return f'"{self.value}"' if isinstance(self.value, str) else str(self.value)

    @property
    def number(self) -> str:
        """The value as text: 0.0 is not -0.0, though they compare equal."""
        return repr(self.value)

    def same_value(self, other: Constant) -> bool:
        if self.type == other.type:
            return self.number == other.number
        return self.value == other.value


def lost_use(before: Constant, after: Constant) -> str:
    """A use that reads two equal constants of one type differently, or ''."""
    if not (before.closed and after.closed):
        return "is not in parentheses, so an operator next to a use can split it"
    if before.in_if is not None and before.in_if != after.in_if:
        return "gives #if another value"
    if before.joins and not after.joins:
        return "is no bare string literal, so it joins no other one"
    return ""


@dataclass(frozen=True)
class _Type:
    rank: int  # 0 int, 1 long, 2 long long
    bits: int
    unsigned: bool
    name: str = ""  # A type below int, until it promotes (C11 6.3.1.1p2).


@dataclass(frozen=True)
class _Int:
    rank: int
    unsigned: bool
    value: int
    narrow: str = ""


@dataclass(frozen=True)
class Widths:
    """The bits of ``long`` and of a pointer; the other types have one width on
    every supported target."""

    long: int = 64
    pointer: int = 64

    @property
    def ranks(self) -> tuple[int, int, int]:
        return 32, self.long, 64


#: What an inventory that names no widths was made for.
LP64 = Widths()
#: C11 6.10.1p4: ``#if`` computes in ``intmax_t`` and ``uintmax_t``.
_PREPROCESSOR = (64, 64, 64)
_RANKS = ("int", "long", "long long")
_INTEGER = re.compile(
    r"(0[xX][0-9a-fA-F]+|0[bB][01]+|0[0-7]*|[1-9]\d*)"
    r"(?:([uU])(ll|LL|[lL])?|(ll|LL|[lL])([uU])?)?"
)
_FLOATING = re.compile(
    r"((?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?|\d+[eE][+-]?\d+)([fFlL]?)"
)
_TYPE_WORDS = frozenset(
    "signed unsigned char short int long const bool _Bool __int64".split()
)


def widths_of(entry: str) -> Widths:
    """The widths an inventory entry of ``<long> <pointer>`` names."""
    match entry.split():
        case [("32" | "64") as long, ("32" | "64") as pointer]:
            return Widths(int(long), int(pointer))
    return LP64


def _fixed(bits: int, unsigned: bool) -> _Type:
    """The type of *bits*; the rank of a wide one is the target's."""
    name = {8: "char", 16: "short"}.get(bits, "")
    if name:
        sign = "unsigned " if unsigned else "signed " if bits == 8 else ""
        return _Type(0, bits, unsigned, sign + name)
    return _Type(int(bits == 64), bits, unsigned)


#: Name -> whether it is unsigned; as wide as a pointer.
_POINTER_SIZED = {
    "size_t": True,
    "ptrdiff_t": False,
    "ssize_t": False,
    "intptr_t": False,
    "uintptr_t": True,
}
_FIXED_TYPES = {
    **{f"uint{n}_t": _fixed(n, True) for n in (8, 16, 32, 64)},
    **{f"int{n}_t": _fixed(n, False) for n in (8, 16, 32, 64)},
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


def evaluate(
    tokens: tuple[str, ...], *, cxx: bool, widths: Widths = LP64
) -> Constant | None:
    """The constant *tokens* are, or None when they are no constant expression
    of literals. ``'a'`` is an ``int`` in C and a ``char`` in C++, and so is a
    comparison an ``int`` and a ``bool``."""
    whole = len(tokens)
    while len(tokens) > 2 and tokens[0] == "(" and _close(tokens) == len(tokens):
        tokens = tokens[1:-1]
    if not tokens:
        return None
    try:
        if all(t.endswith('"') for t in tokens):
            return replace(_string(tokens), joins=len(tokens) == whole)
        if (floating := _floating(tokens)) is not None:
            return floating
        parser = _Parser(tokens, widths, cxx=cxx, casts=True)
        result = parser.whole()
    except (_Unmodelled, RecursionError, ZeroDivisionError):
        return None
    try:
        in_if = _Parser(tokens, widths, cxx=cxx, casts=False).whole().value
    except (_Unmodelled, ZeroDivisionError):
        in_if = None
    sign = "unsigned " if result.unsigned else ""
    return Constant(
        result.narrow or sign + _RANKS[result.rank],
        result.value,
        in_if,
        # A sign binds closer than any operator a client puts beside it.
        closed=len(tokens) < whole or parser.closed,
    )


def _close(tokens: tuple[str, ...]) -> int:
    """The end of the parentheses *tokens* open with, or -1."""
    depth = 0
    for i, token in enumerate(tokens):
        depth += (token in "([") - (token in ")]")
        if depth == 0:
            return i + 1
    return -1


def _unescape(text: str, wide: bool) -> str:
    def one(m: re.Match[str]) -> str:
        code = m[1]
        if code[0] == "x" and len(code) > 1:
            value = int(code[1:], 16)
        elif code[0] in "01234567":
            value = int(code, 8)
        else:
            return _ESCAPES.get(code, m[0])
        if value > 127 or wide:
            # One byte or unit of an encoding the text does not show.
            raise _Unmodelled
        return chr(value)

    return _ESCAPE.sub(one, text)


def _string(tokens: tuple[str, ...]) -> Constant:
    """Adjacent literals are one literal, of the one prefix that is not empty."""
    prefixes = {t[: t.index('"')] for t in tokens} - {""}
    value = "".join(_unescape(t[t.index('"') + 1 : -1], bool(prefixes)) for t in tokens)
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


def _character(token: str) -> int:
    text = _unescape(token[1:-1], False) if token.startswith("'") else ""
    if len(text) != 1 or ord(text) > 127:
        raise _Unmodelled
    return ord(text)


_COMPARE: dict[str, Callable[[int, int], bool]] = {
    "==": lambda x, y: x == y,
    "!=": lambda x, y: x != y,
    "<": lambda x, y: x < y,
    ">": lambda x, y: x > y,
    "<=": lambda x, y: x <= y,
    ">=": lambda x, y: x >= y,
}


def _quotient(x: int, y: int) -> int:
    q = abs(x) // abs(y)
    return q if (x < 0) == (y < 0) else -q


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


class _Parser:
    """The integer constant expressions of C and C++, by precedence climbing."""

    def __init__(
        self, tokens: tuple[str, ...], widths: Widths, *, cxx: bool, casts: bool
    ) -> None:
        self.tokens = tokens
        self.widths = widths
        self.bits: tuple[int, ...] = widths.ranks if casts else _PREPROCESSOR
        self.cxx = cxx
        self.casts = casts
        self.at = 0
        #: Whether no binary operator, ``?:`` or cast is outside parentheses.
        self.closed = True
        self.depth = 0

    def whole(self) -> _Int:
        result = self._conditional()
        if self.at != len(self.tokens):
            raise _Unmodelled
        return result

    # --- tokens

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

    def _opens(self) -> None:
        if self.depth == 0:
            self.closed = False

    # --- grammar

    def _conditional(self) -> _Int:
        test = self._binary(0)
        if not self._take("?"):
            return test
        self._opens()
        yes = self._conditional()
        self._expect(":")
        no = self._conditional()
        chosen = yes if test.value else no
        if self.cxx and yes.narrow and yes.narrow == no.narrow:
            return chosen
        rank, unsigned = self._common(yes, no)
        return self._fit(chosen.value, rank, unsigned)

    def _binary(self, level: int) -> _Int:
        if level == len(_BINARY):
            return self._unary()
        left = self._binary(level + 1)
        while op := self._take(*_BINARY[level]):
            self._opens()
            left = self._apply(op, left, self._binary(level + 1))
        return left

    def _unary(self) -> _Int:
        if op := self._take("+", "-", "~", "!"):
            x = self._unary()
            if op == "!":
                return self._truth(not x.value)
            value = {"+": x.value, "-": -x.value, "~": ~x.value}[op]
            return self._fit(value, x.rank, x.unsigned)
        if self._take("("):
            target = self._cast()
            if target is not None:
                self._opens()
                return self._convert(self._unary(), target)
            self.depth += 1
            inner = self._conditional()
            self.depth -= 1
            self._expect(")")
            return inner
        if self._take("static_cast"):
            self._expect("<")
            return self._called(self._type_name(), ">")
        if (named := self._type_name()) is not None:
            return self._called(named)
        token = self._next()
        self.at += 1
        if token in ("true", "false") and (self.cxx or self.casts):
            return self._truth(token == "true")
        if token.startswith("'"):
            value = _character(token)
            return _Int(0, False, value, "char" if self.cxx else "")
        if not token[:1].isdigit():
            raise _Unmodelled
        return self._literal(token)

    def _called(self, target: _Type | None, closing: str = "") -> _Int:
        """``static_cast<int>(x)`` and ``int(x)``, behind the type's name."""
        if target is None or not self.casts:
            raise _Unmodelled
        if closing:
            self._expect(closing)
        self._expect("(")
        self.depth += 1
        inner = self._conditional()
        self.depth -= 1
        self._expect(")")
        return self._convert(inner, target)

    def _cast(self) -> _Type | None:
        """The type of a parenthesized type name, consumed."""
        start = self.at
        target = self._type_name()
        if target is None or not self._take(")"):
            self.at = start
            return None
        if not self.casts:
            raise _Unmodelled
        return target

    def _of_width(self, bits: int, unsigned: bool) -> _Type:
        """The integer type a target makes one of *bits* with."""
        return _Type(self.widths.ranks.index(bits), bits, unsigned)

    def _type_name(self) -> _Type | None:
        """The integer type the next tokens name, consumed."""
        start = self.at
        if self.tokens[start : start + 2] == ("std", "::"):
            self.at += 2
        words: list[str] = []
        while self._next() in _TYPE_WORDS:
            words.append(self._take(self._next()))
        words = [word for word in words if word != "const"]
        name = self._next()
        if not words and (name in _FIXED_TYPES or name in _POINTER_SIZED):
            self.at += 1
            if name in _POINTER_SIZED:
                return self._of_width(self.widths.pointer, _POINTER_SIZED[name])
            fixed = _FIXED_TYPES[name]
            return fixed if fixed.name else self._of_width(fixed.bits, fixed.unsigned)
        if not words:
            self.at = start
            return None
        if "bool" in words or "_Bool" in words:
            if len(words) > 1:
                raise _Unmodelled
            return _Type(0, 1, True, "bool")
        unsigned = "unsigned" in words
        if "__int64" in words:
            return _Type(2, 64, unsigned)
        if "char" in words:
            plain = not unsigned and "signed" not in words
            return (
                replace(_fixed(8, False), name="char") if plain else _fixed(8, unsigned)
            )
        if "short" in words:
            return _fixed(16, unsigned)
        rank = words.count("long")
        if rank > 2:
            raise _Unmodelled
        return _Type(rank, self.bits[rank], unsigned)

    # --- values

    def _truth(self, value: bool) -> _Int:
        return _Int(0, False, int(value), "bool" if self.cxx else "")

    def _literal(self, token: str) -> _Int:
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
            if not unsigned and value < 1 << (self.bits[rank] - 1):
                return _Int(rank, False, value)
            if (unsigned or digits[0] == "0") and value < 1 << self.bits[rank]:
                return _Int(rank, True, value)
        raise _Unmodelled

    def _fit(self, value: int, rank: int, unsigned: bool) -> _Int:
        bits = self.bits[rank]
        if unsigned:
            return _Int(rank, True, value % (1 << bits))
        if not -(1 << (bits - 1)) <= value < 1 << (bits - 1):
            raise _Unmodelled  # Signed overflow has no value.
        return _Int(rank, False, value)

    def _convert(self, x: _Int, target: _Type) -> _Int:
        if target.name == "bool":
            return _Int(0, False, int(x.value != 0), "bool")
        value = x.value % (1 << target.bits)
        if not target.unsigned and value >= 1 << (target.bits - 1):
            if target.name == "char":
                raise _Unmodelled  # Whether char has a sign is the target's.
            value -= 1 << target.bits
        narrow = target.name
        return _Int(target.rank, target.unsigned and not narrow, value, narrow)

    def _common(self, a: _Int, b: _Int) -> tuple[int, bool]:
        """The usual arithmetic conversions (C11 6.3.1.8)."""
        if a.rank == b.rank:
            return a.rank, a.unsigned or b.unsigned
        high, low = (a, b) if a.rank > b.rank else (b, a)
        if self.bits[high.rank] > self.bits[low.rank]:
            return high.rank, high.unsigned
        return high.rank, high.unsigned or low.unsigned

    def _apply(self, op: str, a: _Int, b: _Int) -> _Int:
        if op == "&&":
            return self._truth(bool(a.value and b.value))
        if op == "||":
            return self._truth(bool(a.value or b.value))
        if op in ("<<", ">>"):
            bits = self.bits[a.rank]
            if not 0 <= b.value < bits:
                raise _Unmodelled
            value = a.value >> b.value
            if op == "<<":
                # A bit shifted into the sign, as in ``1 << 31``: every supported
                # compiler gives the two's complement value.
                value = (a.value << b.value) % (1 << bits)
                if not a.unsigned and value >= 1 << (bits - 1):
                    value -= 1 << bits
            return self._fit(value, a.rank, a.unsigned)
        rank, unsigned = self._common(a, b)
        shared = _Type(rank, self.bits[rank], unsigned)
        x, y = (self._convert(v, shared).value for v in (a, b))
        if op in _COMPARE:
            return self._truth(_COMPARE[op](x, y))
        return self._fit(_ARITHMETIC[op](x, y), rank, unsigned)
