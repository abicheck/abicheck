"""Member function pointers that return other pointers to members."""

from __future__ import annotations

from .simple_template_names import State

SIDES = ("left", "right")
TYPES = (
    tuple(
        f"boxes::{side}::Item boxes::Owner::* (boxes::Owner::*)(void) const"
        for side in SIDES
    ),
    tuple(
        f"int (boxes::{side}::Owner::* (boxes::Owner::*)(void) volatile &&)(int) const &"
        for side in SIDES
    ),
)
PREAMBLE = """namespace boxes {
namespace left { struct Item {}; struct Owner { int run(int) const & { return 1; } }; }
namespace right { struct Item {}; struct Owner { int run(int) const & { return 2; } }; }
struct Owner {
    left::Item a;
    right::Item b;
    using LeftData = left::Item Owner::*;
    using RightData = right::Item Owner::*;
    using LeftMethod = int (left::Owner::*)(int) const &;
    using RightMethod = int (right::Owner::*)(int) const &;
    LeftData data_left() const { return &Owner::a; }
    RightData data_right() const { return &Owner::b; }
    LeftMethod fn_left() volatile && { return &left::Owner::run; }
    RightMethod fn_right() volatile && { return &right::Owner::run; }
};
}
"""


def header(state: State) -> str:
    form = state[-1]

    def factory(index: int, name: str, method: str, alias: str, qualifiers: str) -> str:
        side = SIDES[state[index]]
        address = f"&boxes::Owner::{method}_{side}"
        result = (
            TYPES[index][state[index]],
            f"boxes::Owner::{side.capitalize()}{alias} (boxes::Owner::*)() {qualifiers}",
            f"decltype({address})",
            f"MEMBER_TYPE({address})",
        )[form]
        return f"auto {name}() -> {result} {{ return {address}; }}\n"

    macros = "#define MEMBER_TYPE(address) decltype(address)\n" if form == 3 else ""
    return (
        PREAMBLE
        + macros
        + factory(0, "first", "data", "Data", "const")
        + factory(1, "second", "fn", "Method", "volatile &&")
    )
