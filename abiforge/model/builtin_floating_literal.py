"""Exact types and promoted bits for direct built-in floating initializers."""

from __future__ import annotations

from itertools import product

HEADS = ("floating-point-literal", "floating-point-suffix")
MIN_EDITION = 2020
SUBJECT = "fixture::amount"
MANGLED = "_ZN7fixture6amountE"
TYPES = ("float", "double", "_Float16")
SUFFIXES = ("f", "", "f16")
EXACT = 0x3FE0000000000000
ROUNDED = (0x3FB99999A0000000, 0x3FB999999999999A, 0x3FB9980000000000)
HEX_ROUNDED = ("0x1.99999ap-4", "0x1.999999999999ap-4", "0x1.998p-4")
REPORT_ROUNDED = ("0.10000000149011612", "0.1", "0.0999755859375")
State = tuple[int, int, int]


def states(edition: int) -> tuple[State, ...]:
    return tuple(product(range(3 if edition >= 2023 else 2), range(2), range(4)))


def semantics(state: State) -> int:
    family, argument, _ = state
    return 2 * family + argument


def report_value(state: State) -> str:
    family, argument, _ = state
    return REPORT_ROUNDED[family] if argument else "0.5"


def header(state: State) -> str:
    family, argument, spelling = state
    suffix = SUFFIXES[family]
    if spelling >= 2:
        token = HEX_ROUNDED[family] if argument else "0x1p-1"
    else:
        token = "0.1" if argument else "0.5"
    if spelling % 2:
        if spelling >= 2:
            token = token.upper()
        elif not suffix:
            token += "0"
        suffix = suffix.upper()
    return (
        'extern "C" int anchor();\n'
        f"namespace fixture {{ inline constexpr auto amount = {token}{suffix}; }}\n"
    )


def client(state: State) -> str:
    family, argument, _ = state
    result = ROUNDED[family] if argument else EXACT
    return f"""#include "api.hpp"
static_assert(__is_same(decltype({SUBJECT}), const {TYPES[family]}));
static_assert(__builtin_bit_cast(unsigned long long, static_cast<double>({SUBJECT}))
              == 0x{result:X}ULL);
"""
