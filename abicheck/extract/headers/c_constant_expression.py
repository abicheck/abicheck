# SPDX-License-Identifier: Apache-2.0
"""Evaluate the constants that public macros expand to.

Only what the C and C++ rules fix for the recorded target is evaluated: an
integer constant expression over literals, operators and casts to built-in
integer types. Anything else raises :class:`NotConstant`, and the caller keeps
the tokens. The widths come from the frontend's own predefined macros.
"""

from __future__ import annotations

import re
import struct
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

TOKEN = re.compile(
    r"""(?P<space>\s+)
    |(?P<string>(?:u8|[uUL])?"(?:\\.|[^"\\])*")
    |(?P<char>(?:u8|[uUL])?'(?:\\.|[^'\\])+')
    |(?P<number>\.?\d(?:[eEpP][+-]|'(?=\w)|[\w.])*)
    |(?P<name>[A-Za-z_]\w*)
    |(?P<op>\.\.\.|\#\#|<<|>>|<=|>=|==|!=|&&|\|\||::|->|.)""",
    re.VERBOSE | re.DOTALL,
)
_INTEGER = re.compile(
    r"(0[xX][0-9a-fA-F]+|0[bB][01]+|[0-9]+)([uU]?(?:ll|LL|[lL])?|(?:ll|LL|[lL])[uU])"
)
_FLOAT = re.compile(r"((?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)([fFlL]?)")
_ESCAPES = dict(zip("abfnrtv0\\'\"?", (7, 8, 12, 10, 13, 9, 11, 0, 92, 39, 34, 63)))
#: Rank of a type after the integer promotions.
_INT, _LONG, _LLONG = 1, 2, 3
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
_TYPE_WORDS = frozenset(
    "signed unsigned char short int long const _Bool bool __int64".split()
)
_POINTER_SIZED = {
    "size_t": ("__SIZEOF_SIZE_T__", True),
    "ssize_t": ("__SIZEOF_SIZE_T__", False),
    "ptrdiff_t": ("__SIZEOF_PTRDIFF_T__", False),
    "intptr_t": ("__SIZEOF_POINTER__", False),
    "uintptr_t": ("__SIZEOF_POINTER__", True),
}
_FIXED = re.compile(r"(u?)int(8|16|32|64)_t")


class NotConstant(Exception):
    """The tokens are no integer constant expression this module evaluates."""


@dataclass(frozen=True)
class _Value:
    number: int
    rank: int = _INT
    unsigned: bool = False


def tokenize(text: str) -> list[str]:
    """The preprocessing tokens of *text*, without white space."""
    return [m[0] for m in TOKEN.finditer(text) if m.lastgroup != "space"]


class _Parser:
    def __init__(self, tokens: list[str], sizes: Mapping[str, int]) -> None:
        self.tokens, self.at, self.sizes = tokens, 0, sizes

    def peek(self) -> str:
        return self.tokens[self.at] if self.at < len(self.tokens) else ""

    def take(self, expected: str | None = None) -> str:
        token = self.peek()
        if not token or (expected is not None and token != expected):
            raise NotConstant
        self.at += 1
        return token

    def size(self, macro: str) -> int:
        if macro not in self.sizes:
            raise NotConstant
        return self.sizes[macro] * 8

    def width(self, rank: int) -> int:
        if rank == _LONG:
            return self.size("__SIZEOF_LONG__")
        return 32 if rank == _INT else 64

    def fit(self, number: int, rank: int, unsigned: bool) -> _Value:
        """*number* in its type. Signed overflow has no value in the standard."""
        bits = self.width(rank)
        if unsigned:
            return _Value(number % (1 << bits), rank, True)
        if not -(1 << (bits - 1)) <= number < 1 << (bits - 1):
            raise NotConstant
        return _Value(number, rank, False)

    def literal(self, token: str) -> _Value:
        match = _INTEGER.fullmatch(token.replace("'", ""))
        if match is None:
            raise NotConstant
        digits, suffix = match[1], match[2].lower()
        decimal = not digits.startswith("0")
        try:
            number = int(digits, 0 if decimal or digits[1:2] in tuple("xXbB") else 8)
        except ValueError:
            raise NotConstant from None
        first = _INT + suffix.count("l")
        for rank in range(first, _LLONG + 1):
            bits = self.width(rank)
            if "u" not in suffix and number < 1 << (bits - 1):
                return _Value(number, rank)
            if ("u" in suffix or not decimal) and number < 1 << bits:
                return _Value(number, rank, True)
        raise NotConstant

    def character(self, token: str) -> _Value:
        body = token[1:-1]
        if token[0] != "'":
            raise NotConstant
        number = ord(body) if len(body) == 1 else None
        if len(body) == 2 and body[0] == "\\":
            number = _ESCAPES.get(body[1])
        elif re.fullmatch(r"\\(?:x[0-9a-fA-F]+|[0-7]{1,3})", body):
            number = int(body[2:], 16) if body[1] == "x" else int(body[1:], 8)
        # Above 127 the value depends on the signedness of plain char.
        if number is None or number > 127:
            raise NotConstant
        return _Value(number)

    def type_name(self) -> tuple[int, bool, bool] | None:
        """``(bits, unsigned, is bool)`` when the next tokens name a type."""
        start = self.at
        if self.tokens[start : start + 2] == ["std", "::"]:
            self.at += 2
        words = []
        while self.peek() in _TYPE_WORDS:
            words.append(self.take())
        kept = sorted(w for w in words if w != "const")
        if not kept:
            name = self.peek()
            fixed = _FIXED.fullmatch(name)
            if fixed or name in _POINTER_SIZED:
                self.at += 1
                if fixed:
                    return int(fixed[2]), bool(fixed[1]), False
                macro, unsigned = _POINTER_SIZED[name]
                return self.size(macro), unsigned, False
            self.at = start
            return None
        if kept in (["_Bool"], ["bool"]):
            return 1, True, True
        unsigned = "unsigned" in kept
        core = [w for w in kept if w not in ("signed", "unsigned")]
        if core == ["char"] and kept == ["char"]:
            raise NotConstant  # The signedness of plain char is the target's.
        plain = [w for w in core if w != "int"]
        bits = {
            (): 32,
            ("char",): 8,
            ("short",): 16,
            ("long", "long"): 64,
            ("__int64",): 64,
        }.get(tuple(plain))
        if plain == ["long"]:
            bits = self.width(_LONG)
        if bits is None:
            raise NotConstant
        return bits, unsigned, False

    def convert(self, value: _Value, to: tuple[int, bool, bool]) -> _Value:
        bits, unsigned, boolean = to
        if boolean:
            return _Value(int(value.number != 0))
        number = value.number % (1 << bits)
        if not unsigned and number >= 1 << (bits - 1):
            number -= 1 << bits
        if bits < 32:
            return _Value(number)
        return _Value(number, _INT if bits == 32 else _LLONG, unsigned)

    def unary(self) -> _Value:
        token = self.take()
        if token in ("+", "-", "~", "!"):
            value = self.unary()
            if token == "!":
                return _Value(int(not value.number))
            number = {
                "+": value.number,
                "-": -value.number,
                "~": ~value.number,
            }[token]
            return self.fit(number, value.rank, value.unsigned)
        if token == "(":
            cast = self.type_name()
            if cast is not None:
                self.take(")")
                return self.convert(self.unary(), cast)
            value = self.ternary()
            self.take(")")
            return value
        if token in ("true", "false"):
            return _Value(int(token == "true"))
        if token == "static_cast":
            self.take("<")
            cast = self.type_name()
            self.take(">")
        else:
            self.at -= 1
            cast = self.type_name()
        if cast is not None:
            self.take("(")
            value = self.ternary()
            self.take(")")
            return self.convert(value, cast)
        token = self.take()
        if token[0] == "'":
            return self.character(token)
        return self.literal(token)

    def binary(self, level: int = 0) -> _Value:
        if level == len(_BINARY):
            return self.unary()
        left = self.binary(level + 1)
        while self.peek() in _BINARY[level]:
            operator = self.take()
            left = self.apply(operator, left, self.binary(level + 1))
        return left

    def apply(self, operator: str, left: _Value, right: _Value) -> _Value:
        a, b = left.number, right.number
        if operator in ("&&", "||"):
            return _Value(int((a and b) != 0 if operator == "&&" else bool(a or b)))
        if operator in ("<<", ">>"):
            bits = self.width(left.rank)
            if not 0 <= b < bits:
                raise NotConstant
            shifted = a >> b
            if operator == "<<":
                # A bit shifted into the sign, as in ``1 << 31``: every
                # supported compiler gives the two's complement value.
                shifted = (a << b) % (1 << bits)
                if not left.unsigned and shifted >= 1 << (bits - 1):
                    shifted -= 1 << bits
            return self.fit(shifted, left.rank, left.unsigned)
        rank = max(left.rank, right.rank)
        unsigned = any(
            v.unsigned and self.width(v.rank) == self.width(rank) for v in (left, right)
        )
        a, b = (self.fit(v, rank, unsigned).number for v in (a, b))
        compared = {
            "==": a == b,
            "!=": a != b,
            "<": a < b,
            ">": a > b,
            "<=": a <= b,
            ">=": a >= b,
        }
        if operator in compared:
            return _Value(int(compared[operator]))
        if operator in ("/", "%"):
            if b == 0:
                raise NotConstant
            quotient = abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)
            number = quotient if operator == "/" else a - quotient * b
        else:
            number = {
                "+": a + b,
                "-": a - b,
                "*": a * b,
                "&": a & b,
                "|": a | b,
                "^": a ^ b,
            }[operator]
        return self.fit(number, rank, unsigned)

    def ternary(self) -> _Value:
        condition = self.binary()
        if self.peek() != "?":
            return condition
        self.take("?")
        yes = self.ternary()
        self.take(":")
        no = self.ternary()
        chosen, other = (yes, no) if condition.number else (no, yes)
        # The result has the common type of both arms.
        return self.apply("+", chosen, _Value(0, other.rank, other.unsigned))


def evaluate_integer(tokens: list[str], sizes: Mapping[str, int]) -> int:
    """The value of an integer constant expression, or :class:`NotConstant`."""
    parser = _Parser(tokens, sizes)
    try:
        value = parser.ternary()
    except RecursionError:
        raise NotConstant from None
    if parser.peek():
        raise NotConstant
    return value.number


def _strip_parentheses(tokens: list[str]) -> list[str]:
    while len(tokens) > 2 and tokens[0] == "(" and tokens[-1] == ")":
        depth = 0
        for at, token in enumerate(tokens):
            depth += (token == "(") - (token == ")")
            if depth == 0 and at < len(tokens) - 1:
                return tokens
        tokens = tokens[1:-1]
    return tokens


def _number(token: str) -> str:
    """One spelling for each value of a number token, without its type."""
    plain = token.replace("'", "")
    if match := _INTEGER.fullmatch(plain):
        digits = match[1]
        octal = digits[0] == "0" and digits.isdigit()
        try:
            return str(int(digits, 8 if octal else 0))
        except ValueError:
            return token
    if match := _FLOAT.fullmatch(plain):
        try:
            number = Decimal(match[1])
        except InvalidOperation:  # pragma: no cover - the pattern is stricter
            return token
        if match[2] in ("l", "L"):
            return f"{number.normalize()}L"
        value = float(number)
        if match[2]:
            try:
                value = struct.unpack("f", struct.pack("f", value))[0]
            except OverflowError:
                return token
        return repr(value)
    return token


def literal_text(tokens: list[str]) -> str | None:
    """A normalized string or floating literal, or ``None``."""
    tokens = _strip_parentheses(tokens)
    if tokens and all(re.match(r'(?:u8|[uUL])?"', t) for t in tokens):
        prefixes = {t[: t.index('"')] for t in tokens} - {""}
        if len(prefixes) > 1:
            return None
        body = "".join(t[t.index('"') + 1 : -1] for t in tokens)
        return f'{"".join(prefixes)}"{body}"'
    sign = ""
    if len(tokens) == 2 and tokens[0] in "+-":
        sign, tokens = tokens[0].strip("+"), tokens[1:]
    if len(tokens) == 1 and re.match(r"\.?\d", tokens[0]):
        plain = tokens[0].replace("'", "")
        if not _INTEGER.fullmatch(plain) and _FLOAT.fullmatch(plain):
            return sign + _number(tokens[0])
    return None


def normalized_text(tokens: list[str]) -> str:
    """*tokens* with one spelling for each number and one for the spacing."""
    return " ".join(_number(t) if re.match(r"\.?\d", t) else t for t in tokens)
