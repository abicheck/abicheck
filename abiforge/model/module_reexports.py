"""Two independent direct named re-exports from a primary module interface."""

from __future__ import annotations

from itertools import product

HEAD = "module-import-declaration"
MIN_EDITION = 2020
FACADE = "facade"
TARGETS = ("base.core", "other")
FUNCTIONS = ("entry", "second")
State = tuple[bool, bool, int]
STATES = tuple(product((False, True), (False, True), range(4)))


def interface(state: State) -> str:
    keyword_gap, dot, semicolon_gap = (
        (" ", ".", ""),
        ("  ", " .", " "),
        ("\t", ". ", ""),
        (" ", " . ", "  "),
    )[state[2]]
    lines = [f"export module {FACADE};"]
    for name, exported in zip(TARGETS, state[:2], strict=True):
        prefix = f"export{keyword_gap}" if exported else ""
        lines.append(
            f"{prefix}import{keyword_gap}{name.replace('.', dot)}{semicolon_gap};"
        )
    lines.append('export extern "C" int anchor() { return 0; }')
    return "\n".join([*lines, ""])


def dependency(module: str, function: str) -> str:
    return (
        f'export module {module};\nexport extern "C" int {function}() {{ return 3; }}\n'
    )


def importer(function: str) -> str:
    return f"import {FACADE};\nint main() {{ return {function}() == 3 ? 0 : 1; }}\n"
