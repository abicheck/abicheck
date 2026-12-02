"""Direct jump targets, label sequences, and trailing labels in inline bodies."""

from __future__ import annotations

from itertools import product

HEADS = ("label", "label-seq")
MIN_EDITION = 2023
SUBJECT = "fixture::compute"
STATES = tuple(product(range(2), range(2), range(4)))
State = tuple[int, int, int]

CLIENT = """#include "api.hpp"
int main() { return 10 * fixture::compute(false) + fixture::compute(true); }
"""


def observation(state: State) -> tuple[int, int]:
    destination, edit, _ = state
    left = 1 + 2 * edit
    return left, left if destination == 0 else 2


def header(state: State) -> str:
    destination, _, spelling = state
    left_result, _ = observation(state)
    left, right = ("alpha", "beta") if spelling == 1 else ("left", "right")
    target = (left, right)[destination]
    left_suffix = right_suffix = tail = ""
    if spelling == 2:
        left_suffix, right_suffix = " first:", " second:"
        target = ("first", "second")[destination]
    if spelling == 3:
        tail = " close_one: close_two:"
    body = (
        f"if (jump) goto {target}; goto {left}; "
        f"{left}:{left_suffix} return {left_result}; {right}:{right_suffix} return 2;{tail}"
    )
    return function(body)


def function(body: str) -> str:
    return (
        'extern "C" int anchor();\n'
        f"namespace fixture {{ inline int compute(bool jump) {{ {body} }} }}\n"
    )


def trailing_control(explicit_null: bool) -> str:
    tail = ";" if explicit_null else ""
    return function(
        "int value = 5; { if (jump) goto finish; value = 6; "
        f"finish: alias:{tail} }} return value;"
    )
