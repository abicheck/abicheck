"""Compile-time expansion chooses parameters and owners of member functions."""

from __future__ import annotations

from .simple_template_names import State

HEADS = ("expansion-statement", "expansion-initializer", "expansion-init-list")
MIN_EDITION = 2026
TYPES = (
    (
        "int (boxes::left::Owner::*)(int) const &",
        "int (boxes::left::Owner::*)(long) const &",
    ),
    (
        "int (boxes::left::Owner::*)(int) const &",
        "int (boxes::right::Owner::*)(int) const &",
    ),
)
DWARF_TYPES = (
    (TYPES[0][0], "int (boxes::left::Owner::*)(long int) const &"),
    TYPES[1],
)
PREAMBLE = """namespace boxes {
namespace left {
struct Owner {
int small(int n) const & { return n; }
int large(long n) const & { return static_cast<int>(n); }
};
}
namespace right {
struct Owner { int small(int n) const & { return n; } };
}
using Small = int (left::Owner::*)(int) const &;
using Large = int (left::Owner::*)(long) const &;
using Right = int (right::Owner::*)(int) const &;
[[gnu::used]] static void retain_aliases(Small, Large, Right) {}
}
"""


def header(state: State) -> str:
    first, second, form = state
    options = ("{false, true}", "{false, true,}", "Choices{false, true}", "CHOICES")[
        form
    ]
    empty = (
        "template for (auto unused : {}) { chosen = !wanted; }\n" if form == 3 else ""
    )
    macros = "#define CHOICES {false, true}\n" if form == 3 else ""
    return (
        PREAMBLE + macros + "struct Choices { bool first, second; };\n"
        "consteval bool select(bool wanted) {\n"
        "bool chosen = false;\n"
        f"template for (auto option : {options}) {{ if (option == wanted) chosen = option; }}\n"
        + empty
        + "return chosen;\n"
        "}\n"
        "template<bool pick> consteval auto choose_parameter() {\n"
        "if constexpr (pick) return &boxes::left::Owner::large;\n"
        "else return &boxes::left::Owner::small;\n"
        "}\n"
        "template<bool pick> consteval auto choose_owner() {\n"
        "if constexpr (pick) return &boxes::right::Owner::small;\n"
        "else return &boxes::left::Owner::small;\n"
        "}\n"
        f"auto first() {{ return choose_parameter<select({str(bool(first)).lower()})>(); }}\n"
        f"auto second() {{ return choose_owner<select({str(bool(second)).lower()})>(); }}\n"
    )
