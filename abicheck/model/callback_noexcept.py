# SPDX-License-Identifier: Apache-2.0
"""Exception specifications on a direct pointer to a function."""

from __future__ import annotations

import re

CallableQualifier = bool | str

# Match the pointed-to function's own suffix. Nested declarators and
# nonliteral expressions require separate compiler evidence.
_DIRECT_CALLBACK = re.compile(
    r"(?P<result>[^()]+)\(\s*\*\s*(?:(?:const|volatile)\b\s*)*\)(?P<args>\([^()]*\))"
    r"(?:\s+(?P<spec>noexcept(?:\(\s*(?P<literal>true|false|0|1)\s*\))?))?"
)

# Receiver cv-qualification is part of the base. The CastXML sidecar
# carries only the two qualifiers absent from MethodType.
_MEMBER_POINTER = re.compile(
    r"(?P<result>[^()]+)\(\s*(?P<owner>[^()]+?)::\s*\*\s*"
    r"(?:(?:const|volatile)\b\s*)*\)(?P<args>\([^()]*\))"
    r"(?P<cv>(?:\s+(?:const|volatile)\b)*)\s*(?P<ref>&&|&)?"
    r"(?:\s+(?P<spec>noexcept(?:\(\s*(?P<literal>true|false|0|1)\s*\))?))?"
)
MEMBER_POINTER_SUFFIXES = frozenset(
    {"", " &", " &&", " noexcept", " & noexcept", " && noexcept"}
)


def valid_callable_qualifier(value: object) -> bool:
    return isinstance(value, bool) or (
        isinstance(value, str) and value in MEMBER_POINTER_SUFFIXES
    )


def direct_callback_exception_spec(spelling: str) -> tuple[str, bool] | None:
    match = _DIRECT_CALLBACK.fullmatch(spelling)
    if match is None:
        return None
    nonthrowing = bool(match["spec"]) and match["literal"] not in ("false", "0")
    return f"{match['result'].rstrip()} (*){match['args']}", nonthrowing


def direct_member_pointer_qualifiers(spelling: str) -> tuple[str, str] | None:
    match = _MEMBER_POINTER.fullmatch(spelling)
    if match is None:
        return None
    base = f"{match['result'].rstrip()} ({match['owner'].strip()}::*){match['args']}{match['cv']}"
    suffix = f" {match['ref']}" if match["ref"] else ""
    if match["spec"] and match["literal"] not in ("false", "0"):
        suffix += " noexcept"
    return base, suffix
