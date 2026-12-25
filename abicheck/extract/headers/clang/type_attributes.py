# SPDX-License-Identifier: Apache-2.0
"""The attributes of functions and types that a caller's code depends on."""

from __future__ import annotations

import json
import re
from typing import Any

from ....model import source_name_table as keys
from .ast_inner import ast_inner

__all__ = [
    "MODELLED_ATTRIBUTES",
    "function_attributes",
    "is_nodiscard",
    "typedef_attributes",
]

_TYPEDEFS = {"TypedefDecl", "TypeAliasDecl"}
_ATTRIBUTES = {
    "WarnUnusedResultAttr": "warn_unused_result",
    "NoReturnAttr": "noreturn",
    "CXX11NoReturnAttr": "noreturn",
    "PureAttr": "pure",
    "ConstAttr": "const",
    "C11NoReturnAttr": "noreturn",
    "FormatAttr": "format",
    "FormatArgAttr": "format_arg",
    "RestrictAttr": "malloc",
    "AllocSizeAttr": "alloc_size",
    "AllocAlignAttr": "alloc_align",
    "AssumeAlignedAttr": "assume_aligned",
    "ReturnsTwiceAttr": "returns_twice",
    "SentinelAttr": "sentinel",
}
#: What :data:`keys.SCOPES_MODELLED` states.
MODELLED_ATTRIBUTES = {
    *_ATTRIBUTES.values(),
    keys.NODISCARD_TYPES_MODELLED,
    keys.TYPEDEF_ATTRIBUTES_MODELLED,
}
_ADDRESS_SPACE = re.compile(r"__attribute__\(\(address_space\((\d+)\)\)\)[^*]*")


def function_attributes(node: dict[str, Any]) -> set[str]:
    """The contract attributes the function *node* is declared with."""
    return {
        token
        for child in ast_inner(node)
        if isinstance(child, dict)
        and (token := _ATTRIBUTES.get(str(child.get("kind"))))
    }


def is_nodiscard(node: dict[str, Any]) -> bool:
    return any(
        isinstance(c, dict) and c.get("kind") == "WarnUnusedResultAttr"
        for c in ast_inner(node)
    )


def typedef_attributes(node: dict[str, Any]) -> str:
    """A ``TYPEDEF_ATTRIBUTES`` value. Of several alignments the strictest holds,
    and one whose value clang does not print is left out."""
    if node.get("kind") not in _TYPEDEFS:
        return ""
    found: dict[str, int] = {}
    alignments = [
        int(value)
        for child in ast_inner(node)
        if isinstance(child, dict) and child.get("kind") == "AlignedAttr"
        for operand in ast_inner(child)
        if isinstance(operand, dict)
        and (value := str(operand.get("value") or "")).isdigit()
    ]
    if alignments:
        found["aligned"] = max(alignments)
    if any(
        isinstance(c, dict) and c.get("kind") == "MayAliasAttr" for c in ast_inner(node)
    ):
        found["may_alias"] = 1
    if space := _ADDRESS_SPACE.fullmatch(
        str((node.get("type") or {}).get("qualType") or "")
    ):
        found["address_space"] = int(space[1])
    return json.dumps(found, sort_keys=True) if found else ""
