"""A complete module file with a conditional implementation in its private fragment."""

from __future__ import annotations

from .global_module_fragment import FUNCTION, MODULE, State
from .pp_global_module_fragment import SELECTOR, include_selection

HEADS = ("module-file", "pp-private-module-fragment")
MIN_EDITION = 2020


def interface(state: State) -> str:
    selector = f'#include "{SELECTOR}"'
    preamble = f"module;\n{selector}\n"
    if state[2] & 1:
        preamble = (
            "/* global fragment follows */\n"
            "module; // global fragment\n"
            f"{selector} /* selector */\n"
            "/* primary interface follows */\n"
        )
    selection = include_selection(3 if state[2] & 2 else 0)
    export = "export " if state[0] else ""
    signature = f'extern "C" int {FUNCTION}()'
    return (
        f"{preamble}export module {MODULE};\n"
        f"{export}{signature};\n"
        f"module :private;\n{selection}"
        f"{signature} {{ return ANSWER; }}\n"
    )
