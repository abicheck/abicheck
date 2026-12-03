"""Annotations supply member pointer types to an immediate block."""

from __future__ import annotations

from .simple_template_names import State

HEADS = ("annotation", "annotation-list", "consteval-block-declaration")
MIN_EDITION = 2026
TYPES = (
    (
        "boxes::left::Value (boxes::Owner::*)() const",
        "boxes::right::Value (boxes::Owner::*)() const",
    ),
    (
        "int (boxes::Owner::*)(const boxes::left::Code &) const",
        "int (boxes::Owner::*)(const boxes::right::Code &) const",
    ),
)
DWARF_TYPES = (
    tuple(t.replace(")()", ")(void)") for t in TYPES[0]),
    tuple(t.replace("const boxes::", "const enum boxes::") for t in TYPES[1]),
)
PREAMBLE = """namespace boxes {
namespace left { struct Value { int n; }; enum class Code : int { ok }; }
namespace right { struct Value { int n; }; enum class Code : int { ok }; }
struct Owner {
    left::Value first_left() const { return {1}; }
    right::Value first_right() const { return {2}; }
    int second_left(const left::Code& code) const { return static_cast<int>(code); }
    int second_right(const right::Code& code) const { return static_cast<int>(code); }
};
}
"""


def header(state: State) -> str:
    """Generate two independent annotation values and four in-TU spellings."""
    first, second, form = state
    first_type = f"^^decltype(&Owner::first_{('left', 'right')[first]})"
    second_type = f"^^decltype(&Owner::second_{('left', 'right')[second]})"
    tag = (
        f"[[={first_type}, ={second_type}]] void choices();",
        f"[[={first_type}]] [[={second_type}]] void choices();",
        f"[[={first_type}]] void choices();\nvoid choices [[={second_type}]] ();",
        "#define ANNOTATIONS(first, second) [[=first, =second]]\n"
        f"ANNOTATIONS(({first_type}), ({second_type})) void choices();\n"
        "#undef ANNOTATIONS",
    )[form]
    return (
        "#include <meta>\n"
        + PREAMBLE
        + "namespace boxes {\n"
        + tag
        + """
struct Generated;
consteval {
    using namespace std::meta;
    auto types = annotations_of(^^choices);
    define_aggregate(^^Generated, {
        data_member_spec(extract<info>(types[0]), {.name = "first"}),
        data_member_spec(extract<info>(types[1]), {.name = "second"})
    });
}
}
auto first() { return boxes::Generated{}.first; }
auto second() { return boxes::Generated{}.second; }
"""
    )
