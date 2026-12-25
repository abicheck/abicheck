# SPDX-License-Identifier: Apache-2.0
"""What a written C or C++ type says about calls and about its target.

Grammar only: these read the declarator syntax of a spelling both header
backends and DWARF produce. Whether two types that differ are compatible is
decided by the caller.
"""

from __future__ import annotations

import re

__all__ = ["calls_alike", "named_target", "names_type"]

_TOKEN = re.compile(r"\w+|\S")
#: ``(*`` or ``(Class::*`` opens the declarator of a pointer to function.
_FUNCTION_POINTER = re.compile(r"\((?:[\w:]+::)?\*")
#: Specifiers that promise something about a value and move none.
_PROMISES = frozenset({"const", "volatile", "restrict", "__restrict", "noexcept"})
_TARGET = re.compile(
    r"(?:(?:const|volatile)\s+)*(?:(?:struct|class|union)\s+)?"
    r"(?P<name>[A-Za-z_][\w:]*)\s*(?P<pointer>\*?)"
)


def _calling_contract(spelling: str) -> list[str]:
    """The tokens of *spelling* that say how a call is made.

    Qualifiers of the function pointer itself stay: they say where the pointer
    may live. So do those inside template arguments: they name another type.
    """
    out: list[str] = []
    depth = 0
    in_declarator = False
    for token in _TOKEN.findall(spelling):
        if token == "<":
            depth += 1
        elif token == ">":
            depth -= 1
        elif token == "*" and out and out[-1] in {"(", ":"}:
            in_declarator = True
        elif token == ")":
            in_declarator = False
        if token in _PROMISES and depth == 0 and not in_declarator:
            continue
        out.append(token)
    return out


def calls_alike(old: str, new: str) -> bool:
    """Whether two different function-pointer types are called the same way:
    they differ only in qualifiers behind a pointer or in ``noexcept``."""
    return (
        old != new
        and _FUNCTION_POINTER.search(old) is not None
        and _FUNCTION_POINTER.search(new) is not None
        and _calling_contract(old) == _calling_contract(new)
    )


def named_target(spelling: str) -> tuple[str, str] | None:
    """``(type name, "*" or "")`` of a named type or of one pointer to it."""
    match = _TARGET.fullmatch(spelling.strip())
    return (match["name"], match["pointer"]) if match is not None else None


def names_type(spelling: str, name: str, *, tagged: bool = False) -> bool:
    """Whether *spelling* mentions the type *name*; with *tagged*, only as
    ``struct name``, ``class name`` or ``union name``."""
    tag = r"(?:struct|class|union)\s+" if tagged else ""
    return (
        re.search(rf"(?<![\w:]){tag}{re.escape(name)}(?![\w:])", spelling) is not None
    )
