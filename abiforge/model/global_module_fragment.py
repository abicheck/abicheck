"""Export visibility and an independent value supplied by a global fragment."""

from __future__ import annotations

from itertools import product

HEAD = "global-module-fragment"
MIN_EDITION = 2020
MODULE = "fixture.core"
FUNCTION = "entry"
State = tuple[bool, bool, int]
STATES = tuple(product((False, True), (False, True), range(4)))
VALUES = (3, 5)


def interface(state: State) -> str:
    fragment, directive, declaration = (
        ("module;", '#include "config.hpp"', "export module fixture.core;"),
        ("module ;", ' # include "config.hpp"', "export module fixture .core;"),
        ("\nmodule;", '#include  "config.hpp"', "export module fixture. core;"),
        ("module\t;", '# include\t"config.hpp"', "export module fixture . core;"),
    )[state[2]]
    export = "export " if state[0] else ""
    return (
        f"{fragment}\n{directive}\n{declaration}\n"
        f'{export}extern "C" int {FUNCTION}() {{ return ANSWER; }}\n'
    )


def configuration(state: State) -> str:
    return f"#define ANSWER {VALUES[state[1]]}\n"


IMPORTER = f"import {MODULE};\nint main() {{ return {FUNCTION}(); }}\n"
BINARY_CLIENT = f'extern "C" int {FUNCTION}();\nint main() {{ return {FUNCTION}(); }}\n'
