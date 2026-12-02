"""Independent import visibility of two stable C-linkage symbols."""

from __future__ import annotations

from itertools import product

HEAD = "export-declaration"
MIN_EDITION = 2020
MODULE = "fixture"
INITIALIZER = "_ZGIW7fixture"
FUNCTIONS = {"entry": 3, "second": 7}
STATES = tuple(product((False, True), (False, True), range(4)))
State = tuple[bool, bool, int]


def _function(name: str, result: int, exported: bool, form: int) -> str:
    export = "export " if exported else ""
    linkage = 'extern "C" '
    signature = f"int {name}()"
    body = f"{{ return {result}; }}"
    definition = f"{linkage}{signature} {body}"
    if form == 1:
        return (
            f"export {{ {definition} }}"
            if exported
            else f"{linkage}{signature}\n{body}"
        )
    if form == 2:
        return f"{export}{linkage}{signature};"
    if form == 3:
        return f"{export}{linkage}{{ {signature} {body} }}"
    return export + definition


def interface(state: State) -> str:
    a, b, form = state
    declarations = [
        _function(name, result, exported, form)
        for (name, result), exported in zip(FUNCTIONS.items(), (a, b), strict=True)
    ]
    return f"export module {MODULE};\n" + "\n".join(declarations) + "\n"


def importer(name: str) -> str:
    return f"import {MODULE};\nint main() {{ return {name}() == {FUNCTIONS[name]} ? 0 : 1; }}\n"


def implementation() -> str:
    return (
        "\n".join(
            _function(name, result, False, 0) for name, result in FUNCTIONS.items()
        )
        + "\n"
    )


LINK_CLIENT = """extern "C" int entry();
extern "C" int second();
int main() { return entry() == 3 && second() == 7 ? 0 : 1; }
"""
