# SPDX-License-Identifier: Apache-2.0
"""Reconstruct initialized narrow character arrays from Clang's cooked AST."""

from __future__ import annotations

import re
from typing import Any

from .ast_inner import ast_inner

_ARRAY_TYPE = re.compile(r"const char\[([1-9][0-9]{0,3})\]")
_MAX_EXTENT = 1024
# Clang renders cooked narrow units as printable ASCII, simple escapes,
# or three-digit octal escapes. Reject other dump formats rather than guessing.
_QUOTED_BYTES = re.compile(
    rb'"(?:[ -!#-\[\]-~]|\\(?:[\\\"\'?abfnrtv]|[0-3][0-7]{2}))*"'
)
_ESCAPE = re.compile(rb"\\([0-3][0-7]{2}|.)")
_SIMPLE = dict(zip(b"\\\"'?abfnrtv", b"\\\"'?\a\b\f\n\r\t\v", strict=True))


def _unescape(match: re.Match[bytes]) -> bytes:
    token = match[1]
    if len(token) == 3:
        return bytes((int(token, 8),))
    return bytes((_SIMPLE[token[0]],))


def initialized_string_bytes(node: dict[str, Any]) -> bytes | None:
    """Complete bytes for a direct constexpr narrow char array initializer."""
    if node.get("constexpr") is not True:
        return None
    spelling = node.get("type", {}).get("qualType", "")
    shape = _ARRAY_TYPE.fullmatch(spelling)
    children = ast_inner(node)
    if shape is None or len(children) != 1 or not isinstance(children[0], dict):
        return None
    extent = int(shape[1])
    child = children[0]
    # Braces and parentheses can wrap a single string literal initializer.
    # A list of separate initializers has no single cooked string to decode.
    while child.get("kind") in {"InitListExpr", "ParenExpr"}:
        operands = ast_inner(child)
        if len(operands) != 1 or not isinstance(operands[0], dict):
            return None
        child = operands[0]
    value = child.get("value")
    if (
        extent > _MAX_EXTENT
        or child.get("kind") != "StringLiteral"
        or not isinstance(value, str)
        or not value.isascii()
    ):
        return None
    rendered = value.encode("ascii")
    if _QUOTED_BYTES.fullmatch(rendered) is None:
        return None
    payload = _ESCAPE.sub(_unescape, rendered[1:-1])
    # A C++ string initializer includes its terminator. Clang adjusts the
    # literal AST type to the declared array type even when padding is needed.
    if len(payload) >= extent:
        return None
    return payload.ljust(extent, b"\x00")
