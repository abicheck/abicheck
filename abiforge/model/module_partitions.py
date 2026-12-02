"""Independent partition-name retargets with a stable primary interface."""

from __future__ import annotations

from itertools import product

from .module_reexports import FACADE, FUNCTIONS

HEAD = "module-partition"
MIN_EDITION = 2020
STEMS = ("api", "other")
LEAVES = ("core", "next")
State = tuple[bool, bool, int]
STATES = tuple(product((False, True), (False, True), range(4)))


def targets(state: State) -> tuple[str, str]:
    return f"{STEMS[0]}.{LEAVES[state[0]]}", f"{STEMS[1]}.{LEAVES[state[1]]}"


def relative_name(target: str, spelling: int) -> str:
    colon, dot = ((":", "."), (": ", "."), (":", " ."), (": ", " . "))[spelling]
    return colon + target.replace(".", dot)


def partition(target: str, function: str, spelling: int) -> str:
    name = relative_name(target, spelling)
    return f'export module {FACADE}{name};\nexport extern "C" int {function}() {{ return 3; }}\n'


def interface(state: State) -> str:
    rows = [f"export module {FACADE};"]
    rows.extend(f"export import {relative_name(t, state[2])};" for t in targets(state))
    rows.append('export extern "C" int anchor() { return 0; }')
    return "\n".join([*rows, ""])


def sibling(target: str, function: str) -> str:
    return (
        f"module {FACADE};\nimport :{target};\nint use() {{ return {function}(); }}\n"
    )


PUBLIC_CLIENT = f"import {FACADE};\nint main() {{ return {FUNCTIONS[0]}()+{FUNCTIONS[1]}() != 6; }}\n"
