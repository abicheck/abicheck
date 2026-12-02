"""Nested trailing returns in nofun type IDs, with a pointer and reference choice."""

from __future__ import annotations

from .simple_template_names import State

HEADS = (
    "nofun-type-id",
    "nofun-declarator",
    "ptr-nofun-declarator",
    "noptr-nofun-declarator",
)
MIN_EDITION = 2026
TYPES = ("auto (*)(int) -> int (*)[3]", "auto (&)(int) -> int (*)[3]")
CASTXML_TYPES = ("int[3]* (*)(int)", "int[3]* (&)(int)")


def header(state: State) -> str:
    first, second, form = state
    bound = ("3", "(3)", "1 + 2", "LENGTH")[form]
    param = ("int", "int value", "int", "ARG")[form]

    def factory(name: str, reference: int) -> str:
        indirection = ("*", "&")[reference]
        return (
            f"auto {name}() -> auto ({indirection})({param}) -> int (*)[{bound}] "
            "{ return callback; }\n"
        )

    return (
        "#define LENGTH 3\n"
        "#define ARG int\n"
        "static auto callback(int) -> int (*)[3] { static int data[3]; return &data; }\n"
        + factory("first", first)
        + factory("second", second)
    )
