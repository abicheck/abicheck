"""Direct exports inside named namespaces and exports of namespace definitions."""

from __future__ import annotations

from .module_exports import FUNCTIONS, MODULE, State

HEADS = ("name-declaration", "special-declaration")
MIN_EDITION = 2023
_NAMESPACES = {"entry": "west", "second": "east::detail"}


def interface(state: State) -> str:
    lines = [f"export module {MODULE};"]
    for index, ((name, value), exported) in enumerate(
        zip(FUNCTIONS.items(), state[:2], strict=True)
    ):
        space = _NAMESPACES[name]
        definition = f'extern "C" int {name}() {{ return {value}; }}'
        export = "export " if exported else ""
        if state[2] & (1 << index):
            lines.append(f"{export}namespace {space} {{ {definition} }}")
        else:
            lines.extend((f"namespace {space} {{", f"  {export}{definition}", "}"))
    return "\n".join([*lines, ""])


def importer(name: str) -> str:
    space = _NAMESPACES[name]
    return (
        f"import {MODULE};\nnamespace {space} {{}}\nint main() {{ "
        f"return {space}::{name}() == {FUNCTIONS[name]} ? 0 : 1; }}\n"
    )
