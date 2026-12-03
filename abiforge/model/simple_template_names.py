"""Two independent deduction guides with a stable pair of exported factories."""

from __future__ import annotations

from itertools import product

HEAD = "simple-template-name"
MIN_EDITION = 2026
State = tuple[int, int, int]
STATES = tuple(product(range(2), range(2), range(4)))
FACTORIES = ("first", "second")
SYMBOLS = ("_Z5firstv", "_Z6secondv")
TYPES = ("Box<int>", "Box<long>")


def header(state: State) -> str:
    first, second, form = state

    def call(value: str) -> str:
        return (
            f"Box({value})",
            f"Box{{{value}}}",
            f"Box(({value}))",
            f"DEDUCE({value})",
        )[form]

    first_call = call("1")
    second_call = call("'x'")
    return (
        "template<class T> struct Box { T n; Box(int value) : n(value) {} };\n"
        "inline Box<int> keep_int() { return Box<int>(0); }\n"
        "inline Box<long> keep_long() { return Box<long>(0); }\n"
        "#define DEDUCE(value) Box(value)\n"
        f"Box(int) -> {TYPES[first]};\n"
        f"Box(char) -> {TYPES[second]};\n"
        f"auto first() {{ return {first_call}; }}\n"
        f"auto second() {{ return {second_call}; }}\n"
    )
