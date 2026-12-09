# SPDX-License-Identifier: Apache-2.0
"""Read unnamed records attached to named declarators."""

from collections.abc import Callable
from typing import Any

from ....model.entities import EmbeddedAggregate, EmbeddedAggregateMember
from .ast_inner import ast_inner


def _begin_offset(node: dict[str, Any]) -> int | None:
    offset = (node.get("range") or {}).get("begin", {}).get("offset")
    return offset if type(offset) is int else None


def record_embedded_aggregates(
    node: dict[str, Any], bit_width: Callable[[dict[str, Any]], int | None]
) -> dict[str, EmbeddedAggregate] | None:
    """Join direct fields to unnamed tags with the same declarator start."""
    tags: dict[int, EmbeddedAggregate | None] = {}
    embedded: dict[str, EmbeddedAggregate] = {}
    for child in ast_inner(node):
        if not isinstance(child, dict):
            continue
        kind = child.get("kind")
        name = child.get("name")
        if kind in ("RecordDecl", "CXXRecordDecl") and not name:
            if (offset := _begin_offset(child)) is not None:
                tags[offset] = (
                    None if offset in tags else _read_members(child, bit_width)
                )
        elif kind == "FieldDecl" and name and tags:
            offset = _begin_offset(child)
            shape = tags.get(offset) if offset is not None else None
            if shape is None:
                continue
            spelling = (child.get("type") or {}).get("qualType") or ""
            if f"(unnamed {shape.kind} at " in spelling:
                embedded[name] = shape
    return embedded or None


def _read_members(
    node: dict[str, Any], bit_width: Callable[[dict[str, Any]], int | None]
) -> EmbeddedAggregate | None:
    kind = node.get("tagUsed")
    if kind not in ("struct", "union") or node.get("completeDefinition") is not True:
        return None
    members: list[EmbeddedAggregateMember] = []
    for child in ast_inner(node):
        if not isinstance(child, dict) or child.get("isImplicit"):
            continue
        if child.get("kind") != "FieldDecl":
            return None
        name = child.get("name")
        info = child.get("type") or {}
        spelling = info.get("desugaredQualType") or info.get("qualType")
        width = bit_width(child) if child.get("isBitfield") else None
        if not name or not spelling or (child.get("isBitfield") and width is None):
            return None
        members.append(EmbeddedAggregateMember(name, spelling, width))
    return EmbeddedAggregate(kind, tuple(members)) if members else None
