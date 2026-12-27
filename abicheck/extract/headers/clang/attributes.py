# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Clang JSON contract-attribute normalization helpers."""

from __future__ import annotations

import re
from typing import Any

from ....model.cc_attributes import (
    CLANG_X86_CALLING_CONVENTIONS,
    UNAVAILABLE_ATTRIBUTE,
)
from .ast_inner import ast_inner


def _follows_type_operator(qualtype: str, paren_index: int) -> bool:
    """Whether a parenthesized group is a ``typeof``-like type operand."""
    end = paren_index
    while end > 0 and qualtype[end - 1].isspace():
        end -= 1
    start = end
    while start > 0 and (qualtype[start - 1].isalnum() or qualtype[start - 1] == "_"):
        start -= 1
    return qualtype[start:end] in {
        "decltype",
        "typeof",
        "__typeof",
        "__typeof__",
        "typeof_unqual",
    }


def _function_qualifiers(qualtype: str) -> str:
    """Return qualifiers after the outer function parameter list."""
    bracket = 0
    idx = 0
    while idx < len(qualtype):
        ch = qualtype[idx]
        if ch in "<[":
            bracket += 1
        elif ch in ">]":
            bracket = max(0, bracket - 1)
        elif ch == "(" and bracket == 0:
            depth = 1
            j = idx + 1
            while j < len(qualtype) and depth:
                if qualtype[j] == "(":
                    depth += 1
                elif qualtype[j] == ")":
                    depth -= 1
                j += 1
            if _follows_type_operator(qualtype, idx):
                idx = j
                continue
            tail = qualtype[j:]
            # A FunctionDecl returning a pointer to function is rendered by
            # Clang as e.g. ``void (*(void))(int) __attribute__((ms_abi))``.
            # The first parenthesized group is that declaration's parameter
            # list; a following function suffix belongs to its *return type*,
            # so an attribute after it must not be assigned to the declaration.
            if tail.lstrip().startswith("("):
                return ""
            return tail
        idx += 1
    return ""


# clang attribute node kinds → normalized contract-attribute tokens (matching
# the castxml spellings so cross-frontend snapshots stay comparable).
_CLANG_ATTR_TOKENS: dict[str, str] = {
    "NoReturnAttr": "noreturn",
    "C11NoReturnAttr": "noreturn",
    "NonNullAttr": "nonnull",
    "ReturnsNonNullAttr": "returns_nonnull",
    "RestrictAttr": "malloc",
    "FormatAttr": "format",
    "FormatArgAttr": "format_arg",
    "AllocSizeAttr": "alloc_size",
    "AllocAlignAttr": "alloc_align",
    "WarnUnusedResultAttr": "warn_unused_result",
    "SentinelAttr": "sentinel",
    "CDeclAttr": "cdecl",
    "StdCallAttr": "stdcall",
    "FastCallAttr": "fastcall",
    "ThisCallAttr": "thiscall",
    "VectorCallAttr": "vectorcall",
    "MSABIAttr": "ms_abi",
    "SysVABIAttr": "sysv_abi",
    "RegparmAttr": "regparm",
    "ConstAttr": "const",
    "PureAttr": "pure",
    "UnavailableAttr": UNAVAILABLE_ATTRIBUTE,
}


def _rejects_calls(node: dict[str, Any]) -> bool:
    """Whether an ``ErrorAttr`` is ``error`` and not ``warning``.

    The AST gives both GNU attributes one node kind and no spelling. The token
    length at the written location tells them apart, underscored or not."""
    begin = (node.get("range") or {}).get("begin") or {}
    return (begin.get("spellingLoc") or begin).get("tokLen") in {5, 9}


#: A function type that itself is ``noreturn``. Clang writes the attribute
#: after the outer parameter list, also when a function pointer is returned.
_NORETURN_SUFFIX = re.compile(r"\s*__attribute__\s*\(\(\s*noreturn\s*\)\)")
_LAST_ATTRIBUTE = re.compile(r"\s*__attribute__\s*\(\([^()]*(?:\([^()]*\))?\)\)")


def _noreturn_type(qualtype: str) -> bool:
    """Whether the function type *qualtype* is ``noreturn`` itself.

    In ``void (*(int) __attribute__((noreturn)))(char)`` the inner list is the
    function's. An attribute after the outer one belongs to the function that
    the returned pointer names."""
    if "noreturn" not in qualtype:
        return False
    if suffix := _function_qualifiers(qualtype):
        return _NORETURN_SUFFIX.search(suffix) is not None
    start = qualtype.find("(")
    while start >= 0:
        depth, end = 0, start
        for end in range(start, len(qualtype)):
            depth += (qualtype[end] == "(") - (qualtype[end] == ")")
            if depth == 0:
                break
        group = qualtype[start + 1 : end].lstrip()
        if not group.startswith(("*", "&", "^")):
            tail = qualtype[end + 1 :]
            while attribute := _LAST_ATTRIBUTE.match(tail):
                if _NORETURN_SUFFIX.fullmatch(attribute[0]):
                    return True
                tail = tail[attribute.end() :]
            return False
        start = qualtype.find("(", start + 1)
    return False


def _clang_attr_arg_tokens(child: dict[str, Any]) -> list[str]:
    """Return ordered ABI-significant argument scalars from an attribute node."""
    args: list[str] = []

    def _walk(nodes: Any) -> None:
        for sub in nodes or []:
            if not isinstance(sub, dict):
                continue
            value = sub.get("value")
            if isinstance(value, bool):
                _walk(ast_inner(sub))
            elif isinstance(value, int):
                args.append(str(value))
            elif isinstance(value, str) and value:
                args.append(value.strip('"'))
            else:
                _walk(ast_inner(sub))

    _walk(ast_inner(child))
    return args


def _target_default_abi_attribute(target_triple: str | None) -> str | None:
    """Return the explicit default ABI token for known x86-64 targets."""
    if not target_triple:
        return None
    parts = target_triple.lower().split("-")
    if not parts or parts[0] not in {"x86_64", "amd64"}:
        return None
    if "windows" in parts:
        return "ms_abi"
    if any(
        os_name in parts
        for os_name in (
            "linux",
            "android",
            "darwin",
            "freebsd",
            "netbsd",
            "openbsd",
            "solaris",
        )
    ):
        return "sysv_abi"
    return None


def clang_contract_attributes(
    node: dict[str, Any], *, target_triple: str | None = None
) -> list[str]:
    """Normalize Clang function contract/calling-convention attributes.

    Public (no leading underscore) since ``extract.headers.clang.functions``
    reads it across the module boundary -- ``_clang_contract_attributes``
    below is kept as a back-compat alias for every existing caller spelling
    the old private name (Codex review, PR #940).
    """
    tokens: set[str] = set()
    for child in ast_inner(node):
        if not isinstance(child, dict):
            continue
        kind = str(child.get("kind", ""))
        token = _CLANG_ATTR_TOKENS.get(kind)
        if kind == "ErrorAttr" and _rejects_calls(child):
            tokens.add(UNAVAILABLE_ATTRIBUTE)
        if token:
            arg_tokens = _clang_attr_arg_tokens(child)
            if arg_tokens:
                token = f"{token}({','.join(arg_tokens)})"
            tokens.add(token)

    conventions = {"ms_abi", "sysv_abi"}
    target = (target_triple or "").split("-")
    if target[0] == "x86_64" and "linux" in target:
        conventions |= CLANG_X86_CALLING_CONVENTIONS
    type_obj = node.get("type")
    if isinstance(type_obj, dict):
        effective_type = type_obj.get("desugaredQualType")
        if not isinstance(effective_type, str) or not effective_type:
            effective_type = type_obj.get("qualType")
        if isinstance(effective_type, str):
            qualifiers = _function_qualifiers(effective_type)
            if _noreturn_type(effective_type):
                tokens.add("noreturn")
            for spelling in conventions:
                if re.search(rf"__attribute__\s*\(\(\s*{spelling}\s*\)\)", qualifiers):
                    tokens.add(spelling)

    default_abi = _target_default_abi_attribute(target_triple)
    if default_abi is not None:
        tokens.discard(default_abi)
    return sorted(tokens)


#: Back-compat alias -- see :func:`clang_contract_attributes`'s own docstring.
_clang_contract_attributes = clang_contract_attributes
