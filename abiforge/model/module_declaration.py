"""Primary module declarations with argument-free attribute specifiers."""

from __future__ import annotations

from .module_exports import MODULE, State, interface as export_interface

HEADS = ("module-declaration", "pp-module")
MIN_EDITION = 2020


def interface(state: State) -> str:
    form = state[2]
    tail = ("", " [[]] [[ ]]", " [[forge_vendor::marker]]", " [[MOD_ATTR]]")[form]
    preamble = "module;\n#define MOD_ATTR forge_vendor::marker\n" if form == 3 else ""
    _, body = export_interface((state[0], state[1], 0)).split("\n", 1)
    return f"{preamble}export module {MODULE}{tail};\n{body}"
