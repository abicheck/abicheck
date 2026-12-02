"""Conditional includes and macro-selected headers in a global module fragment."""

from __future__ import annotations

from .global_module_fragment import FUNCTION, MODULE, State

HEAD = "pp-global-module-fragment"
MIN_EDITION = 2020
HEADERS = ("core.hpp", "next.hpp")
SELECTOR = "selector.hpp"


def interface(state: State) -> str:
    first, second = (f'"{h}"' for h in HEADERS)
    directives = {
        "include": (f"#include {first}", f"#include {second}", ""),
        "macro": (
            f"#define CONFIG {first}",
            f"#define CONFIG {second}",
            "#include CONFIG\n",
        ),
    }
    first_arm, second_arm, tail = directives["include" if state[2] < 2 else "macro"]
    if state[2] % 2:
        opening, first_arm, second_arm = "#if SELECT", second_arm, first_arm
    else:
        opening = "#if !SELECT"
    preamble = f"{opening}\n{first_arm}\n#else\n{second_arm}\n#endif\n{tail}"
    if state[2] == 3:
        preamble = f"#if defined(SELECT)\n{preamble}#endif\n"
    export = "export " if state[0] else ""
    return (
        f'module;\n#include "{SELECTOR}"\n{preamble}'
        f"export module {MODULE};\n"
        f'{export}extern "C" int {FUNCTION}() {{ return ANSWER; }}\n'
    )
