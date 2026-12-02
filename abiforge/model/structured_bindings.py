"""C++26 binding lists, local names, attributes and selected elements."""

from __future__ import annotations

from itertools import product

HEADS = ("structured-binding-declaration", "sb-identifier-list", "sb-identifier")
MIN_EDITION = 2026
State = tuple[int, int, int]
STATES = tuple(product(range(2), range(2), range(4)))


def observation(state: State) -> tuple[int, int]:
    first, second, _ = state
    return 1 + first, 3 + second


def header(state: State, *, attribute: str = "maybe_unused") -> str:
    first, second, spelling = state
    left, right, front, back = (
        ("a", "b", "c", "d") if spelling & 1 else ("left", "right", "front", "back")
    )
    attr = f" [[{attribute}]]" if spelling & 2 else ""
    return (
        'extern "C" int anchor();\n'
        "namespace fixture {\n"
        "struct Pair { int first; int second; };\n"
        "inline int compute(bool other) {\n"
        f"    auto [{left}{attr}, {right}] = Pair{{1, 2}};\n"
        f"    auto [{front}, {back}{attr}] = Pair{{3, 4}};\n"
        f"    return other ? {(front, back)[second]} : {(left, right)[first]};\n"
        "}\n"
        "}\n"
    )
