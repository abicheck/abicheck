# SPDX-License-Identifier: Apache-2.0
"""What a written C or C++ type says about calls and about its target.

Grammar only: these read the declarator syntax of a spelling both header
backends and DWARF produce. Whether two types that differ are compatible is
decided by the caller.
"""

from __future__ import annotations

import re

__all__ = ["calls_alike", "named_target", "names_type", "without_qualifiers"]

_TOKEN = re.compile(r"\w+|\S")
#: ``(*`` or ``(Class::*`` opens the declarator of a pointer to function or array.
_POINTER_GROUP = re.compile(r"\((?:[\w:]+::)?\*")
#: Specifiers that promise something about a value and move none.
_PROMISES = frozenset({"const", "volatile", "restrict", "__restrict", "noexcept"})
_TARGET = re.compile(
    r"(?:(?:const|volatile)\s+)*(?:(?:struct|class|union)\s+)?"
    r"(?P<name>[A-Za-z_][\w:]*)\s*(?P<pointer>\*?)"
)


def _contracts(spelling: str) -> tuple[list[str], list[str]]:
    """The tokens of *spelling* that say how a call is made, and those that say
    what type the function has.

    The first list lacks every promise that moves no value. A qualifier of the
    function pointer itself stays: it says where the pointer may live, unless a
    further ``*`` or ``&`` follows. The second list lacks only the qualifiers of
    the pointers to the function. Both keep what is inside template arguments:
    it names another type.
    """
    called: list[str] = []
    typed: list[str] = []
    depth = 0
    own: list[str] = []  # what is left of the pointer's own declarator
    tokens = _TOKEN.findall(spelling)
    for at, token in enumerate(tokens):
        declares = bool(own)
        own = own[1:]
        if token == "*" and at and tokens[at - 1] in {"(", ":"}:
            rest = tokens[at + 1 :]
            own = rest[: rest.index(")")] if ")" in rest else rest
        depth += {"<": 1, ">": -1}.get(token, 0)
        promise = token in _PROMISES and depth == 0
        if not promise or (declares and not {"*", "&"}.intersection(own)):
            called.append(token)
        if not promise or not declares:
            typed.append(token)
    return called, typed


def _points_to_function(spelling: str) -> bool:
    """Whether a pointer declarator in *spelling* is followed by parameters."""
    for match in _POINTER_GROUP.finditer(spelling):
        depth = 0
        for at in range(match.start(), len(spelling)):
            depth += {"(": 1, ")": -1}.get(spelling[at], 0)
            if depth == 0:
                if spelling[at + 1 :].lstrip().startswith("("):
                    return True
                break
    return False


def calls_alike(old: str, new: str) -> bool:
    """Whether two spellings point to different function types that are called the
    same way: they differ in qualifiers behind a pointer or in ``noexcept``."""
    if not (_points_to_function(old) and _points_to_function(new)):
        return False
    (called, typed), (calls_now, types_now) = _contracts(old), _contracts(new)
    return called == calls_now and typed != types_now


def without_qualifiers(spelling: str) -> str:
    """The tokens of *spelling* without ``const`` and ``volatile``, which move no
    storage wherever they stand."""
    kept = (t for t in _TOKEN.findall(spelling) if t not in ("const", "volatile"))
    return " ".join(kept)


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
