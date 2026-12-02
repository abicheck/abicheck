"""Two independently selected branches entered through binding conditions."""

from __future__ import annotations

from .structured_bindings import State

HEAD = "condition-declaration"
MIN_EDITION = 2026


def header(state: State, *, attribute: str = "maybe_unused") -> str:
    first, second, spelling = state
    ready, left, right = (
        ("available", "value", "fallback") if spelling == 1 else ("ready", "a", "b")
    )
    prefix = f"[[{attribute}]] " if spelling == 3 else ""
    attr = f" [[{attribute}]]" if spelling == 2 else ""

    def branch(selection: int, low: int) -> str:
        truth = ("true", "false")[selection]
        return (
            f"if ({prefix}auto [{ready}, {left}{attr}, {right}] "
            f"= Board{{{truth}, {low}, {low + 1}}}) return {left}; else return {right};"
        )

    return (
        'extern "C" int anchor();\n'
        "namespace fixture {\n"
        "struct Board {\n"
        "    bool ready; int first; int second;\n"
        "    constexpr explicit operator bool() const { return ready; }\n"
        "};\n"
        "inline int compute(bool other) {\n"
        f"    if (other) {{ {branch(second, 3)} }}\n"
        f"    {branch(first, 1)}\n"
        "}\n"
        "}\n"
    )
