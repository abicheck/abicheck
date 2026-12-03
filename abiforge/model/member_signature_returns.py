"""Member function pointers returning callbacks and multidimensional array references."""

from __future__ import annotations

from .simple_template_names import State

SIDES = ("left", "right")
TYPES = (
    tuple(
        f"int (* (boxes::Owner::*)(void) const)(const boxes::{side}::Item &)"
        for side in SIDES
    ),
    tuple(
        f"const boxes::{side}::Item (& (boxes::Owner::*)(void) const)[2][3]"
        for side in SIDES
    ),
)
PREAMBLE = """namespace boxes {
namespace left { struct Item { int value; }; }
namespace right { struct Item { int value; }; }
using LeftCallback = int (*)(const left::Item&);
using RightCallback = int (*)(const right::Item&);
using LeftGrid = const left::Item (&)[2][3];
using RightGrid = const right::Item (&)[2][3];
static const left::Item left_grid[2][3]{};
static const right::Item right_grid[2][3]{};
struct Owner {
    LeftCallback cb_left() const { return nullptr; }
    RightCallback cb_right() const { return nullptr; }
    LeftGrid grid_left() const { return left_grid; }
    RightGrid grid_right() const { return right_grid; }
};
}
"""


def header(state: State) -> str:
    first, second, form = state

    def factory(index: int, name: str, method: str, kind: str) -> str:
        side = SIDES[state[index]]
        address = f"&boxes::Owner::{method}_{side}"
        result = (
            TYPES[index][state[index]],
            f"boxes::{side.capitalize()}{kind} (boxes::Owner::*)() const",
            f"decltype({address})",
            f"MEMBER_TYPE({address})",
        )[form]
        return f"auto {name}() -> {result} {{ return {address}; }}\n"

    macros = "#define MEMBER_TYPE(address) decltype(address)\n" if form == 3 else ""
    return (
        PREAMBLE
        + macros
        + factory(0, "first", "cb", "Callback")
        + factory(1, "second", "grid", "Grid")
    )
