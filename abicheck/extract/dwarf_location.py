# SPDX-License-Identifier: Apache-2.0
"""Evaluate a DWARF member-location expression to a byte offset.

The expression is a program for DWARF's stack machine that starts with the
containing object's address. A member's offset is what it adds to that
address, so every stack entry is kept as ``addresses * address + constant``:
an operation whose result depends on the address itself has no exact offset
(``None``), and no value is ever guessed in its place, because a guessed
offset manufactures a layout change or hides one.
"""

from __future__ import annotations

import operator
from collections.abc import Callable, Iterator
from dataclasses import dataclass

__all__ = ["evaluate_location_expr"]


class _Unevaluable(Exception):
    """The expression has no exact offset."""


@dataclass(frozen=True)
class _Value:
    """``addresses * object_address + constant``."""

    constant: int
    addresses: int = 0


def _quotient(a: int, b: int) -> int:
    """Signed division, truncated toward zero as DWARF defines it."""
    if b == 0:
        raise _Unevaluable("division by zero")
    return abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)


def _unsigned(
    compute: Callable[[int, int], int], limit: int | None = None
) -> Callable[[int, int], int]:
    """*compute*, refusing operands whose bits depend on the address size."""

    def checked(a: int, b: int) -> int:
        if a < 0 or b < 0 or (limit is not None and b >= limit):
            raise _Unevaluable("depends on the address size")
        return compute(a, b)

    return checked


def _remainder(a: int, b: int) -> int:
    if b == 0:
        raise _Unevaluable("division by zero")
    return a % b


#: Operations defined on constants only (``second op top``).
_BINARY: dict[int, Callable[[int, int], int]] = {
    0x1A: operator.and_,
    0x1B: _quotient,
    0x1D: _unsigned(_remainder),
    0x1E: operator.mul,
    0x21: operator.or_,
    0x24: _unsigned(operator.lshift, 32),
    0x25: _unsigned(operator.rshift),
    0x26: _unsigned(operator.rshift),
    0x27: operator.xor,
}
#: Comparisons, which also hold between two values at the same address.
_COMPARISONS: dict[int, Callable[[int, int], bool]] = {
    0x29: operator.eq,
    0x2A: operator.ge,
    0x2B: operator.gt,
    0x2C: operator.le,
    0x2D: operator.lt,
    0x2E: operator.ne,
}
_UNARY: dict[int, Callable[[int], int]] = {
    0x19: abs,
    0x1F: operator.neg,
    0x20: operator.invert,
}
#: DW_OP_const1u .. DW_OP_const8s, constu, consts: push the operand.
_CONSTANTS = range(0x08, 0x12)
_PLUS_UCONST = 0x23
_PICK = 0x15
_ONE_BYTE = {0x08: False, 0x09: True, _PICK: False}
_LEB128 = {0x10: False, 0x11: True, _PLUS_UCONST: False}


def evaluate_location_expr(expr: list[object]) -> int | None:
    """The offset *expr* adds to the object's address, or ``None``.

    An item is a pyelftools ``DWARFExprOp``, an ``(opcode, operand)`` tuple, or
    a byte of the raw expression. ``None`` for a stack underflow, a missing or
    truncated operand, a non-opcode item, and an operation that needs a running
    program (a dereference, a register) or a branch. A raw multi-byte constant
    (``DW_OP_const2u`` and wider) also has none: the bytes alone do not state
    their order.
    """
    stack = [_Value(0, addresses=1)]
    try:
        for op, operand in _operations(expr):
            _apply(op, operand, stack)
        if not stack or stack[-1].addresses not in (0, 1):
            return None
    except _Unevaluable:
        return None
    return stack[-1].constant


def _operations(expr: list[object]) -> Iterator[tuple[int, int | None]]:
    items = iter(expr)
    for item in items:
        if isinstance(item, tuple):
            yield _parsed(item)
        elif not isinstance(item, int):
            raise _Unevaluable(f"non-opcode item {item!r}")
        elif item in _LEB128:
            yield item, _leb128(items, signed=_LEB128[item])
        elif item in _ONE_BYTE:
            byte = _byte(items)
            yield item, byte - 256 if _ONE_BYTE[item] and byte > 127 else byte
        else:
            yield item, None


def _parsed(item: tuple[object, ...]) -> tuple[int, int | None]:
    if hasattr(item, "args"):  # a DWARFExprOp: item[1] is the op's name
        op, args = getattr(item, "op", None), tuple(item.args)
    else:
        op, args = (item[0], item[1:]) if item else (None, ())
    if not isinstance(op, int):
        raise _Unevaluable(f"non-integer opcode {op!r}")
    return op, args[0] if args and isinstance(args[0], int) else None


def _byte(items: Iterator[object]) -> int:
    byte = next(items, None)
    if not isinstance(byte, int):
        raise _Unevaluable("truncated operand")
    return byte


def _leb128(items: Iterator[object], *, signed: bool) -> int:
    result = shift = 0
    while True:
        byte = _byte(items)
        result |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            return result - (1 << shift) if signed and byte & 0x40 else result


def _apply(op: int, operand: int | None, stack: list[_Value]) -> None:
    if op in _CONSTANTS:
        stack.append(_Value(_required(operand)))
    elif 0x30 <= op <= 0x4F:  # DW_OP_lit0 .. DW_OP_lit31
        stack.append(_Value(op - 0x30))
    elif op == _PLUS_UCONST:
        top = _entry(stack, 0)
        stack[-1] = _Value(top.constant + _required(operand), top.addresses)
    elif op in (0x1C, 0x22):  # DW_OP_minus, DW_OP_plus
        second, top = _entry(stack, 1), stack.pop()
        sign = 1 if op == 0x22 else -1
        stack[-1] = _Value(
            second.constant + sign * top.constant,
            second.addresses + sign * top.addresses,
        )
    elif op in _BINARY:
        second, top = _entry(stack, 1), stack.pop()
        stack[-1] = _Value(_BINARY[op](_constant(second), _constant(top)))
    elif op in _COMPARISONS:
        second, top = _entry(stack, 1), stack.pop()
        if second.addresses != top.addresses:
            raise _Unevaluable("compares with the object's address")
        stack[-1] = _Value(int(_COMPARISONS[op](second.constant, top.constant)))
    elif op in _UNARY:
        stack[-1] = _Value(_UNARY[op](_constant(_entry(stack, 0))))
    else:
        _rearrange(op, operand, stack)


def _rearrange(op: int, operand: int | None, stack: list[_Value]) -> None:
    if op == 0x12:  # DW_OP_dup
        stack.append(_entry(stack, 0))
    elif op == 0x13:  # DW_OP_drop
        _entry(stack, 0)
        stack.pop()
    elif op == 0x14:  # DW_OP_over
        stack.append(_entry(stack, 1))
    elif op == _PICK:
        stack.append(_entry(stack, _required(operand)))
    elif op == 0x16:  # DW_OP_swap
        _entry(stack, 1)
        stack[-2:] = [stack[-1], stack[-2]]
    elif op == 0x17:  # DW_OP_rot: the top entry becomes the third
        _entry(stack, 2)
        stack[-3:] = [stack[-1], stack[-3], stack[-2]]
    elif op != 0x96:  # DW_OP_nop
        raise _Unevaluable(f"DW_OP 0x{op:02x} has no static value")


def _entry(stack: list[_Value], depth: int) -> _Value:
    if not 0 <= depth < len(stack):
        raise _Unevaluable("stack underflow")
    return stack[-1 - depth]


def _required(operand: int | None) -> int:
    if operand is None:
        raise _Unevaluable("missing operand")
    return operand


def _constant(value: _Value) -> int:
    if value.addresses:
        raise _Unevaluable("computes with the object's address")
    return value.constant
