"""C++26 friend type specifier lists with two independent clients."""

from __future__ import annotations

from itertools import product

HEADS = (
    "friend-type-declaration",
    "friend-type-specifier-list",
    "friend-type-specifier",
)
MIN_EDITION = 2026
State = tuple[bool, bool, int]
STATES = tuple(product((False, True), (False, True), range(4)))
TYPES = ("First", "Second", "Sibling")
PROBES = tuple(
    (
        name.lower(),
        f"struct api::{name} {{ static int read(const Vault& v) {{ return v.value; }} }};",
    )
    for name in TYPES
)
PACK_CONTROL = """template<class... Friends> class Vault {
    int value = 1;
    friend Friends...;
};
struct First;
struct Second;
"""


def header(state: State) -> str:
    first, second, spelling = state
    selected = [
        name
        for name, include in zip(TYPES, (first, second, True), strict=True)
        if include
    ]
    if spelling == 3:
        selected.reverse()
    prefix = ("", "struct ", "typename Names::", "")[spelling]
    friends = ", ".join(prefix + name for name in selected)
    return (
        'extern "C" int anchor();\n'
        "namespace api {\n"
        "struct First; struct Second; struct Sibling;\n"
        "struct Names { using First = api::First; using Second = api::Second; "
        "using Sibling = api::Sibling; };\n"
        f"class Vault {{ int value = 11; friend {friends}; }};\n"
        "}\n"
    )
