"""Named module identity and independent client initializer dependencies."""

from __future__ import annotations

from itertools import product

HEADS = ("module-name", "module-name-qualifier")
MIN_EDITION = 2020
NAMES = tuple(
    f"{prefix}.{leaf}" for prefix in ("fixture", "sandbox") for leaf in ("core", "next")
)
STATES = tuple(product(range(len(NAMES)), (False, True), range(4)))
State = tuple[int, bool, int]


def initializer(name: str) -> str:
    return "_ZGI" + "".join(
        f"W{len(component)}{component}" for component in name.split(".")
    )


def interface(state: State) -> str:
    name, active, form = state
    separator = (".", " .", ". ", " . ")[form]
    module = NAMES[name].replace(".", separator)
    seed = "seed" if active else "3"
    return (
        f"export module {module};\n"
        f"static volatile int seed = 3;\nstatic int state = {seed};\n"
        'export extern "C" int entry() { return state; }\n'
    )


def importer(name: str) -> str:
    return f"import {name};\nint main() {{ return entry() == 3 ? 0 : 1; }}\n"
