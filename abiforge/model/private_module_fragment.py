"""Independent export visibility and definition placement around a private fragment."""

from __future__ import annotations

from .module_exports import FUNCTIONS, MODULE, State

HEAD = "private-module-fragment"
MIN_EDITION = 2020


def interface(state: State) -> str:
    public = [f"export module {MODULE};"]
    private = ["module :private;"]
    for (name, result), exported, moved in zip(
        FUNCTIONS.items(),
        state[:2],
        (bool(state[2] & 1), bool(state[2] & 2)),
        strict=True,
    ):
        signature = f'extern "C" int {name}()'
        definition = f"{signature} {{ return {result}; }}"
        prefix = "export " if exported else ""
        if moved:
            public.append(f"{prefix}{signature};")
            private.append(definition)
        else:
            public.append(prefix + definition)
    return "\n".join([*public, *private, ""])
