"""Reflected types and values in two independent data-member pointers."""

from __future__ import annotations

from .simple_template_names import State

HEADS = (
    "computed-type-specifier",
    "reflect-expression",
    "reflection-name",
    "splice-expression",
    "splice-scope-specifier",
    "splice-specialization-specifier",
    "splice-specifier",
    "splice-type-specifier",
)
MIN_EDITION = 2026
TYPES = (
    ("int boxes::left::Owner::*", "long boxes::left::Owner::*"),
    ("int boxes::left::Owner::*", "int boxes::right::Owner::*"),
)
DWARF_TYPES = (
    ("int boxes::left::Owner::*", "long int boxes::left::Owner::*"),
    TYPES[1],
)
PREAMBLE = """namespace boxes {
namespace left { struct Owner { int n; long m; }; }
namespace right { struct Owner { int n; long m; }; }
using Small = int left::Owner::*;
using Large = long left::Owner::*;
using Right = int right::Owner::*;
template<class T, class C> struct Pointer { using type = T C::*; };
template struct Pointer<int, left::Owner>;
template struct Pointer<long, left::Owner>;
template struct Pointer<int, right::Owner>;
[[gnu::used]] static void retain_aliases(
    Small, Large, Right, Pointer<int, left::Owner>::type,
    Pointer<long, left::Owner>::type, Pointer<int, right::Owner>::type
) {}
}
"""


def header(state: State) -> str:
    first, second, form = state

    def factory(name: str, member_type: str, side: str, field: str, alias: str) -> str:
        owner = f"boxes::{side}::Owner"
        member = f"{owner}::{field}"
        result = (
            f"[:^^{member_type} {owner}::*:]",
            f"[:^^boxes::{alias}:]",
            f"[: (^^decltype(&{member})) :]",
            f"template [:^^boxes::Pointer:]<{member_type}, {owner}>::type",
        )[form]
        value = (
            f"&{member}",
            f"&[:^^{member}:]",
            f"&[:^^boxes::{side}:]::Owner::{field}",
            f"&{member}",
        )[form]
        return f"auto {name}() -> {result} {{ return {value}; }}\n"

    return (
        PREAMBLE
        + factory(
            "first",
            ("int", "long")[first],
            "left",
            ("n", "m")[first],
            ("Small", "Large")[first],
        )
        + factory(
            "second", "int", ("left", "right")[second], "n", ("Small", "Right")[second]
        )
    )
