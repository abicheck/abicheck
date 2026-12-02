"""Direct cooked floating literals with independently varied arguments and operators."""

from __future__ import annotations

import itertools

HEAD = "user-defined-floating-point-literal"
MIN_EDITION = 2020
SUBJECT = "fixture::amount"
STATES = tuple(itertools.product((4, 8), (2, 3), ("decimal", "alternate")))
VALUES = (2, 3, 4, 6)
State = tuple[int, int, str]


def value(state: State) -> int:
    coefficient, quarters, _ = state
    return coefficient * quarters // 4


def header(state: State, edition: int) -> str:
    coefficient, quarters, spelling = state
    if spelling == "decimal":
        token = {2: "0.5", 3: "0.75"}[quarters]
    elif edition >= 2017:
        token = {2: "0x1p-1", 3: "0x1.8p-1"}[quarters]
    else:
        token = {2: ".50", 3: ".750"}[quarters]
    specifier = "consteval" if edition >= 2020 else "constexpr"
    return f"""extern "C" int anchor();
namespace fixture {{
{specifier} int operator""_units(long double v) {{ return int(v * {coefficient}); }}
constexpr int amount = {token}_units;
}}
"""


def client(expected: int) -> str:
    return f'#include "api.hpp"\nstatic_assert({SUBJECT} == {expected}, "frozen literal value");\n'
