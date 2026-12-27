# SPDX-License-Identifier: Apache-2.0
"""What each calling-convention macro of a translation unit stands for.

Clang prints ``CB int (*)(int)`` for a field declared through
``#define CB __attribute__((ms_abi))`` and names the attribute nowhere in that
declaration, so the name alone cannot be compared with another macro or with
the plain attribute. The ``-E -dD`` stream of the same parse defines it.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ...model.cc_attributes import CC_ATTRIBUTE_BASES

__all__ = ["CONVENTION_MACROS", "convention_macros", "stored_convention_macros"]

#: Key on a Clang AST root.
CONVENTION_MACROS = "_abicheck_convention_macros"

_DEFINE = re.compile(r"#define ([A-Za-z_]\w*)(?: (.*))?$")
_NAME = re.compile(r"[A-Za-z_]\w*")
_ATTRIBUTE = re.compile(
    r"__attribute(?:__)?\s*\(\(\s*(\w+)\s*\)\)|\[\[\s*(?:gnu|clang)::(\w+)\s*\]\]"
)


def _convention(name: str, bodies: dict[str, set[str]]) -> str | None:
    """The one convention *name* expands to, through macros it names."""
    for _ in range(8):
        body = bodies.get(name, set())
        if len(body) != 1:
            return None
        name = next(iter(body))
        if attribute := _ATTRIBUTE.fullmatch(name):
            word = (attribute[1] or attribute[2]).strip("_")
            return word if word in CC_ATTRIBUTE_BASES else None
        if not _NAME.fullmatch(name):
            return None
    return None


def convention_macros(text: str) -> str | None:
    """JSON ``{macro: convention}`` of a ``-E -dD`` *text*, ``None`` without any.

    ``""`` is the convention a plain declaration of the target already has. A
    macro with two definitions, or with anything but one attribute in its
    body, is left out."""
    bodies: dict[str, set[str]] = {}
    for line in text.splitlines():
        if line.startswith("#define ") and (found := _DEFINE.match(line)):
            bodies.setdefault(found[1], set()).add((found[2] or "").strip())
    default = ""
    if "__x86_64__" in bodies:
        default = "ms_abi" if "_WIN32" in bodies else "sysv_abi"
    table = {
        name: "" if convention == default else convention
        for name in bodies
        if (convention := _convention(name, bodies)) is not None
    }
    return json.dumps(table, sort_keys=True) if table else None


def stored_convention_macros(root: dict[str, Any]) -> dict[str, str]:
    stored = root.get(CONVENTION_MACROS)
    try:
        table = json.loads(stored) if isinstance(stored, str) else {}
    except ValueError:
        return {}
    if not isinstance(table, dict):
        return {}
    return {k: v for k, v in table.items() if isinstance(v, str)}
