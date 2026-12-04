# SPDX-License-Identifier: Apache-2.0
"""Read simple references to member pointers from compiler-rendered types."""

from __future__ import annotations

import re
from typing import NamedTuple

from .fundamental_type import is_fundamental_type_spelling

_QUALIFIED_NAME = r"(?:::)?[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*"
_BUILTIN = r"[A-Za-z_]\w*(?:\s+[A-Za-z_]\w*)*"
_CV = r"(?:(?:const|volatile)\b\s*)*"
_SLOT = rf"(?P<owner>{_QUALIFIED_NAME})::\s*\*\s*(?P<value_cv>{_CV})(?P<outer_ref>&&?)"
_DATA_REFERENCE = re.compile(rf"(?P<base>{_BUILTIN})\s+{_SLOT}")
_FIXED_BOUND = r"\[\s*[1-9][0-9]*\s*\]"
_NAMED_ELEMENT = (
    rf"(?P<leading_cv>{_CV})(?P<element>{_QUALIFIED_NAME})"
    r"(?P<trailing_cv>(?:\s+(?:const|volatile)\b)*)"
)
_ARRAY_REFERENCE = re.compile(
    rf"(?P<base>{_NAMED_ELEMENT}|{_BUILTIN})\s*\(\s*{_SLOT}\s*\)"
    rf"(?P<bounds>\s*(?:\[\s*\]|{_FIXED_BOUND})(?:\s*{_FIXED_BOUND})*)"
)
_METHOD_REFERENCE = re.compile(
    rf"(?P<base>{_BUILTIN})\s*\(\s*{_SLOT}\s*\)\s*"
    rf"\((?P<args>[^()]*)\)\s*(?P<method_cv>{_CV})(?P<method_ref>&&?)?"
    r"(?:\s*(?P<spec>noexcept)(?:\(\s*(?P<literal>true|false|0|1)\s*\))?)?"
)


class DirectMemberPointerReference(NamedTuple):
    owner: str
    outer_ref: str
    spelling: str
    named_element: str | None = None


def _builtin(spelling: str) -> str | None:
    if re.fullmatch(_BUILTIN, spelling) and is_fundamental_type_spelling(spelling):
        return " ".join(spelling.split())
    return None


def _cv(spelling: str) -> str:
    words = spelling.split()
    return " ".join(word for word in ("const", "volatile") if word in words)


def _arguments(spelling: str) -> str | None:
    if spelling.strip() in {"", "void"}:
        return ""
    parameters = [part.strip() for part in spelling.split(",")]
    rendered = []
    for index, param in enumerate(parameters):
        if param == "..." and index == len(parameters) - 1:
            rendered.append(param)
        elif (name := _builtin(param)) is not None:
            rendered.append(name)
        else:
            return None
    return ", ".join(rendered)


def direct_member_pointer_reference(
    spelling: str,
) -> DirectMemberPointerReference | None:
    """Read a single outer reference to a member pointer.

    The caller must establish the owner and any named array element. Other
    leaves are builtin. The pointer's array type can have an unknown outer
    bound, with positive fixed bounds kept in declarator order.
    """
    if "::*" not in spelling:
        return None
    method = _METHOD_REFERENCE.fullmatch(spelling)
    array = _ARRAY_REFERENCE.fullmatch(spelling) if method is None else None
    match = method or array or _DATA_REFERENCE.fullmatch(spelling)
    if match is None:
        return None
    base = _builtin(match["base"])
    named_element = None
    if base is None:
        if array is None or array["element"] is None:
            return None
        named_element = array["element"].removeprefix("::")
        qualifiers = _cv(f"{array['leading_cv']} {array['trailing_cv']}")
        base = f"{qualifiers} {named_element}" if qualifiers else named_element
    owner = match["owner"].removeprefix("::")
    outer_ref = match["outer_ref"]
    value_cv = _cv(match["value_cv"])
    pointer = f"{owner}::*" + (f"{value_cv} " if value_cv else "") + outer_ref
    if array is not None:
        bounds = "".join(array["bounds"].split())
        return DirectMemberPointerReference(
            owner, outer_ref, f"{base} ({pointer}){bounds}", named_element
        )
    if method is None:
        return DirectMemberPointerReference(owner, outer_ref, f"{base} {pointer}")
    args = _arguments(method["args"])
    if args is None:
        return None
    suffix = " " + _cv(method["method_cv"]) if method["method_cv"].strip() else ""
    if method["method_ref"]:
        suffix += f" {method['method_ref']}"
    if method["spec"] and method["literal"] not in ("false", "0"):
        suffix += " noexcept"
    return DirectMemberPointerReference(
        owner, outer_ref, f"{base} ({pointer})({args}){suffix}"
    )
