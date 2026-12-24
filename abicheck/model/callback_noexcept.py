# SPDX-License-Identifier: Apache-2.0
"""Spelling and exception specifications for direct callable declarators."""

from __future__ import annotations

import re
from typing import NamedTuple

from .qualified_name_split import enclosing_close_positions

CallableQualifier = bool | str
MEMBER_POINTER_REFERENCE_EVIDENCE = "member-pointer-reference:"
MEMBER_POINTER_VALUE_EVIDENCE = "member-pointer-value:"

# Match the pointed-to or referenced function's own suffix. Nested declarators and
# nonliteral expressions require separate compiler evidence.
_DIRECT_FUNCTION_INDIRECTION = re.compile(
    r"(?P<result>[^()]+)\(\s*(?:(?P<ref>&&?)\s*|\*\s*(?:(?:const|volatile)\b\s*)*)\)"
    r"\((?P<args>[^()]*)\)"
    r"(?:\s+(?P<spec>noexcept(?:\(\s*(?P<literal>true|false|0|1)\s*\))?))?"
)

# Receiver cv-qualification is part of the base. The CastXML sidecar
# carries only the two qualifiers absent from MethodType.
_MEMBER_POINTER = re.compile(
    r"(?P<result>[^()]+)\(\s*(?P<owner>[^\s()*][^()]*?)::\s*\*\s*"
    r"(?:(?:const|volatile)\b\s*)*\)(?P<args>\([^()]*\))"
    r"(?P<cv>(?:\s+(?:const|volatile)\b)*)\s*(?P<ref>&&|&)?"
    r"(?:\s+(?P<spec>noexcept(?:\(\s*(?P<literal>true|false|0|1)\s*\))?))?"
)
_NAMED_OWNER = r"(?:::)?[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*"
_SIMPLE_OWNER = re.compile(_NAMED_OWNER)
_DATA_MEMBER_POINTER = re.compile(
    rf"[^()]+?\s+(?P<owner>{_NAMED_OWNER})::\s*\*\s*"
    r"(?:(?:const|volatile)\b\s*)*"
)
_ORDINARY_MEMBER_POINTER_WRAPPER = re.compile(
    r"(?P<member>::\s*\*\s*(?:(?:const|volatile)\b\s*)*)\*\s*"
    r"(?:(?:const|volatile)\b\s*)*(?=\)|$)"
)
MEMBER_POINTER_SUFFIXES = frozenset(
    {"", " &", " &&", " noexcept", " & noexcept", " && noexcept"}
)


def normalize_callable_parentheses(spelling: str) -> str:
    """Canonicalize spacing around parentheses unless literals are present."""
    if '"' in spelling or "'" in spelling:
        return spelling
    return re.sub(r"\s*([()])\s*", r"\1", spelling)


def rvalue_std_function(
    declared: str, resolved: str, identities: tuple[str, ...] | None
) -> str | None:
    """Read a non-cv rvalue reference to a known std::function specialization."""
    if not resolved.endswith(("&&", "& &")) or declared.strip().startswith(
        ("const ", "volatile ")
    ):
        return None
    target = resolved.rstrip(" &")
    head, sep, argument = target.partition("<")
    if not sep or not argument.endswith(">"):
        return None
    signature = argument[:-1].rstrip()
    if not signature.endswith(")"):
        return None
    # std::function accepts R(Args...), with a single top-level parameter
    # group and no exception specification or cv/ref qualifier.
    first_group = next(
        (
            index
            for index, char in enumerate(signature)
            if char == "(" and not enclosing_close_positions(signature, index)
        ),
        0,
    )
    if not first_group or enclosing_close_positions(signature, first_group + 1) != [
        len(signature)
    ]:
        return None
    if head == "std::function":
        return target
    # A bare name needs the producer's exact standard-library identity.
    qualified = f"std::{target}"
    if head == "function" and identities == (qualified,):
        return qualified
    return None


def valid_callable_qualifier(value: object) -> bool:
    return isinstance(value, bool) or (
        isinstance(value, str)
        and (
            value in MEMBER_POINTER_SUFFIXES
            or callable_pointer_type(value) is not None
            or member_pointer_reference_evidence(value) is not None
            or member_pointer_value_evidence(value) is not None
        )
    )


def member_pointer_reference_evidence(value: str) -> str | None:
    if not value.startswith(MEMBER_POINTER_REFERENCE_EVIDENCE):
        return None
    spelling = value.removeprefix(MEMBER_POINTER_REFERENCE_EVIDENCE)
    return spelling if "::*" in spelling and "&" in spelling else None


def member_pointer_value_evidence(value: str) -> str | None:
    if not value.startswith(MEMBER_POINTER_VALUE_EVIDENCE):
        return None
    spelling = value.removeprefix(MEMBER_POINTER_VALUE_EVIDENCE)
    return spelling if "::*" in spelling else None


class DirectFunctionIndirection(NamedTuple):
    result: str
    indirection: str
    arguments: str
    nonthrowing: bool


def direct_function_indirection(spelling: str) -> DirectFunctionIndirection | None:
    """Read a single pointer or reference around an ungrouped function type."""
    match = _DIRECT_FUNCTION_INDIRECTION.fullmatch(spelling)
    if match is None:
        return None
    nonthrowing = bool(match["spec"]) and match["literal"] not in ("false", "0")
    return DirectFunctionIndirection(
        match["result"].rstrip(), match["ref"] or "*", match["args"], nonthrowing
    )


def direct_callback_exception_spec(spelling: str) -> tuple[str, bool] | None:
    callback = direct_function_indirection(spelling)
    if callback is None or callback.indirection != "*":
        return None
    return f"{callback.result} (*)({callback.arguments})", callback.nonthrowing


def direct_member_pointer_qualifiers(spelling: str) -> tuple[str, str] | None:
    match = _MEMBER_POINTER.fullmatch(spelling)
    if match is None:
        return None
    base = f"{match['result'].rstrip()} ({match['owner'].strip()}::*){match['args']}{match['cv']}"
    suffix = f" {match['ref']}" if match["ref"] else ""
    if match["spec"] and match["literal"] not in ("false", "0"):
        suffix += " noexcept"
    return base, suffix


def _direct_member_pointer_match(spelling: str) -> re.Match[str] | None:
    match = _MEMBER_POINTER.fullmatch(spelling) or _DATA_MEMBER_POINTER.fullmatch(
        spelling
    )
    return match if match and _SIMPLE_OWNER.fullmatch(match["owner"].strip()) else None


def direct_member_pointer_owner(spelling: str) -> str | None:
    """Read the named owner, optionally under one ordinary pointer."""
    match = _direct_member_pointer_match(spelling)
    if match is None:
        unwrapped, count = _ORDINARY_MEMBER_POINTER_WRAPPER.subn(
            r"\g<member>", spelling, count=1
        )
        if count:
            match = _direct_member_pointer_match(unwrapped)
    return match["owner"].strip().removeprefix("::") if match else None


def member_pointer_type_with_owner(spelling: str, owner: str) -> str | None:
    """Replace the written owner of a direct declarator with its resolved name."""
    match = _direct_member_pointer_match(spelling)
    if match is None:
        return None
    start, end = match.span("owner")
    return spelling[:start] + owner + spelling[end:]


def callable_pointer_type(spelling: str) -> str | None:
    """Canonical type of a supported direct callable pointer spelling."""
    if "::*" in spelling:
        method = direct_member_pointer_qualifiers(spelling)
        return "".join(method) if method is not None else None
    callback = direct_callback_exception_spec(spelling)
    if callback is None:
        return None
    base, nonthrowing = callback
    return base + (" noexcept" if nonthrowing else "")
