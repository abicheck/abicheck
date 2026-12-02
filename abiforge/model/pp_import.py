"""Object-like macro spellings of two independently re-exported named modules."""

from __future__ import annotations

from .module_reexports import FACADE, TARGETS, State, interface as literal_interface

HEAD = "pp-import"
MIN_EDITION = 2020


def interface(state: State) -> str:
    form = state[2]
    if form == 0:
        return literal_interface(state)
    lines = [f"export module {FACADE};"]
    for index, (target, exported) in enumerate(zip(TARGETS, state[:2], strict=True)):
        macro = f"TARGET_{index}"
        prefix, dot, leaf = target.rpartition(".")
        if form == 2 and dot:
            lines.append(f"#define {macro} {leaf}")
            spelling = prefix + dot + macro
        elif form == 2:
            spelling = target
        elif form == 3:
            lines.extend(
                (f"#define {macro} LEAF_{index}", f"#define LEAF_{index} {target}")
            )
            spelling = macro
        else:
            lines.append(f"#define {macro} {target}")
            spelling = macro
        lines.append(f"{'export ' if exported else ''}import {spelling};")
    lines.extend(('export extern "C" int anchor() { return 0; }', ""))
    return "\n".join(lines)
