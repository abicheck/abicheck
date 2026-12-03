"""Independently vary the scoped type reached through a pointer or callback."""

from __future__ import annotations

from .simple_template_names import State

TYPES = (
    (
        "int (boxes::Owner::*)(boxes::left::Item * const *) const",
        "int (boxes::Owner::*)(boxes::right::Item * const *) const",
    ),
    (
        "int (boxes::Owner::*)(int (*)(const boxes::left::Item &)) const",
        "int (boxes::Owner::*)(int (*)(const boxes::right::Item &)) const",
    ),
)
PREAMBLE = """namespace boxes {
namespace left { struct Item { int value; }; }
namespace right { struct Item { int value; }; }
using LeftPointer = left::Item* const*;
using RightPointer = right::Item* const*;
using LeftCallback = int (*)(const left::Item&);
using RightCallback = int (*)(const right::Item&);
struct Owner {
    int pointer_left(LeftPointer) const { return 1; }
    int pointer_right(RightPointer) const { return 2; }
    int left(LeftCallback) const { return 3; }
    int right(RightCallback) const { return 4; }
};
}
"""


def header(state: State) -> str:
    first, second, form = state
    pointee = f"&boxes::Owner::pointer_{('left', 'right')[first]}"
    callback = f"&boxes::Owner::{('left', 'right')[second]}"
    args = (
        ("LeftPointer", "RightPointer")[first],
        ("LeftCallback", "RightCallback")[second],
    )

    def factory(index: int, name: str, address: str, arg: str) -> str:
        result = (
            TYPES[index][state[index]],
            f"int (boxes::Owner::*)(boxes::{arg}) const",
            f"decltype({address})",
            f"MEMBER_TYPE({address})",
        )[form]
        return f"auto {name}() -> {result} {{ return {address}; }}\n"

    macros = "#define MEMBER_TYPE(address) decltype(address)\n" if form == 3 else ""
    return (
        PREAMBLE
        + macros
        + factory(0, "first", pointee, args[0])
        + factory(1, "second", callback, args[1])
    )
