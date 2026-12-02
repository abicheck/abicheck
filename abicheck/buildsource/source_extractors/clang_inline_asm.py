# SPDX-License-Identifier: Apache-2.0
"""Recover direct basic-asm strings omitted by Clang's JSON AST."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..source_abi import INLINE_ASM_PAYLOAD
from .clang_nodes import _hash

_ASM_OPEN = re.compile(r"\s*asm\s*\(")
_ASM_STRING = re.compile(
    r'\s*(?:R"(?P<delimiter>[^ ()\\\t\r\n\v\f]{0,16})\('
    r'(?P<raw>.*?)\)(?P=delimiter)"|'
    r'"(?P<ordinary>(?:[^"\\\r\n]|\\["\\nt])*)")',
    re.DOTALL,
)
_ESCAPES = {'"': '"', "\\": "\\", "n": "\n", "t": "\t"}


def _payload(statement: str) -> str | None:
    """Decode supported narrow literals, preserving assembly text and order."""
    opener = _ASM_OPEN.match(statement)
    if opener is None:
        return None
    cursor = opener.end()
    values: list[str] = []
    while token := _ASM_STRING.match(statement, cursor):
        if token["raw"] is not None:
            values.append(token["raw"])
        else:
            values.append(
                re.sub(r"\\(.)", lambda match: _ESCAPES[match[1]], token["ordinary"])
            )
        cursor = token.end()
    if not values or statement[cursor:].strip() != ")":
        return None
    return "".join(values)


def _statement(node: dict[str, Any], file: str, source: bytes) -> str | None:
    span = node.get("range")
    if not isinstance(span, dict):
        return None
    first, last = span.get("begin"), span.get("end")
    if not isinstance(first, dict) or not isinstance(last, dict):
        return None
    for point in (first, last):
        if {"expansionLoc", "spellingLoc"} & point.keys() or point.get(
            "file", file
        ) != file:
            return None
    start, end, width = first.get("offset"), last.get("offset"), last.get("tokLen")
    if type(start) is not int or type(end) is not int or type(width) is not int:
        return None
    if not 0 <= start <= end < end + width <= len(source):
        return None
    try:
        return source[start : end + width].decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        return None


def inline_asm_relation(body: dict[str, Any], file: str) -> dict[str, str]:
    """Record complete payload evidence for direct basic asm in one body."""
    stack: list[Any] = [body]
    values: list[str] = []
    source: bytes | None = None
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        kind = node.get("kind")
        children = node.get("inner")
        if kind == "MSAsmStmt":
            return {}
        if kind == "GCCAsmStmt":
            if children or not file:
                return {}
            if source is None:
                try:
                    source = Path(file).read_bytes()
                except (OSError, ValueError):
                    return {}
            statement = _statement(node, file, source)
            payload = _payload(statement) if statement is not None else None
            if payload is None:
                return {}
            values.append(payload)
        if isinstance(children, list):
            stack.extend(reversed(children))
    return (
        {INLINE_ASM_PAYLOAD: _hash("basic-asm", json.dumps(values))} if values else {}
    )
