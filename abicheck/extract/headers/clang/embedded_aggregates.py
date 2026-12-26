# SPDX-License-Identifier: Apache-2.0
"""Read unnamed records attached to named declarators or injected fields."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, Any

from ....model.entities import EmbeddedAggregate, EmbeddedAggregateMember
from .ast_inner import ast_inner

if TYPE_CHECKING:
    from .context import _Decl

_DIRECT_AGGREGATE = re.compile(
    r"(?:(?:const|volatile) )*(?P<tag>struct|union) (?:[^()]+::)?"
    r"\(unnamed(?: (?P=tag))? at .+:\d+:(\d+)\)"
)


def _begin_offset(node: dict[str, Any]) -> int | None:
    offset = (node.get("range") or {}).get("begin", {}).get("offset")
    return offset if type(offset) is int else None


def record_embedded_aggregates(
    node: dict[str, Any],
    bit_width: Callable[[dict[str, Any]], int | None],
    *,
    injected: set[str] | None = None,
) -> dict[str, EmbeddedAggregate] | None:
    """Join fields to unnamed tags with the same declarator start."""
    embedded: dict[str, EmbeddedAggregate] = {}
    for field, tag in _fields_and_unnamed_tags(node):
        if tag is None:
            continue
        name = field.get("name")
        if injected is not None:
            if not name and field.get("isImplicit"):
                groups = _read_injected_groups(tag, bit_width)
                if groups is not None:
                    outer, nested = groups
                    members = {member.name for member in outer.members}
                    if members <= injected:
                        embedded.update(_name_groups(outer, nested))
            continue
        spelling = (field.get("type") or {}).get("qualType") or ""
        if name and (match := _DIRECT_AGGREGATE.fullmatch(spelling)):
            shape = _read_members(tag, bit_width)
            if shape is not None and match["tag"] == shape.kind:
                embedded[name] = shape
    return embedded or None


def _fields_and_unnamed_tags(
    node: dict[str, Any],
) -> Iterator[tuple[dict[str, Any], dict[str, Any] | None]]:
    tags: dict[int, dict[str, Any] | None] = {}
    for child in ast_inner(node):
        if not isinstance(child, dict):
            continue
        kind = child.get("kind")
        if kind in ("RecordDecl", "CXXRecordDecl") and not child.get("name"):
            if (offset := _begin_offset(child)) is not None:
                tags[offset] = None if offset in tags else child
        elif kind == "FieldDecl":
            offset = _begin_offset(child)
            yield child, tags.get(offset) if offset is not None else None


def _name_groups(
    outer: EmbeddedAggregate, nested: dict[str, EmbeddedAggregate]
) -> dict[str, EmbeddedAggregate]:
    # A member name anchors each group. The path distinguishes a nested
    # group from an ancestor that injects all the same field names.
    anchor = min(member.name for member in outer.members)
    return {anchor: outer} | {f"{anchor}/{key}": shape for key, shape in nested.items()}


def _read_injected_groups(
    node: dict[str, Any], bit_width: Callable[[dict[str, Any]], int | None]
) -> tuple[EmbeddedAggregate, dict[str, EmbeddedAggregate]] | None:
    kind = node.get("tagUsed")
    if kind not in ("struct", "union") or node.get("completeDefinition") is not True:
        return None
    members: list[EmbeddedAggregateMember] = []
    nested: dict[str, EmbeddedAggregate] = {}
    injected = {
        child.get("name")
        for child in ast_inner(node)
        if isinstance(child, dict) and child.get("kind") == "IndirectFieldDecl"
    }
    for field, tag in _fields_and_unnamed_tags(node):
        if field.get("isImplicit") and not field.get("name"):
            groups = _read_injected_groups(tag, bit_width) if tag is not None else None
            if groups is None:
                return None
            outer, children = groups
            if not all(member.name in injected for member in outer.members):
                return None
            members.extend(outer.members)
            nested.update(_name_groups(outer, children))
        elif (member := _read_member(field, bit_width)) is not None:
            members.append(member)
        else:
            return None
    if not members or len({member.name for member in members}) != len(members):
        return None
    return EmbeddedAggregate(kind, tuple(members)), nested


def _read_member(
    field: dict[str, Any], bit_width: Callable[[dict[str, Any]], int | None]
) -> EmbeddedAggregateMember | None:
    name = field.get("name")
    info = field.get("type") or {}
    spelling = info.get("desugaredQualType") or info.get("qualType")
    width = bit_width(field) if field.get("isBitfield") else None
    if not name or not spelling or (field.get("isBitfield") and width is None):
        return None
    return EmbeddedAggregateMember(name, spelling, width)


def _read_members(
    node: dict[str, Any], bit_width: Callable[[dict[str, Any]], int | None]
) -> EmbeddedAggregate | None:
    kind = node.get("tagUsed")
    if kind not in ("struct", "union") or node.get("completeDefinition") is not True:
        return None
    members: list[EmbeddedAggregateMember] = []
    for child in ast_inner(node):
        if (
            not isinstance(child, dict)
            or child.get("isImplicit")
            or child.get("kind") == "FullComment"
            # ``#pragma GCC visibility push`` gives every record a
            # VisibilityAttr child, as ``__attribute__`` gives its own.
            or (child.get("kind") or "").endswith("Attr")
        ):
            continue
        if (
            child.get("kind") != "FieldDecl"
            or (member := _read_member(child, bit_width)) is None
        ):
            return None
        members.append(member)
    return EmbeddedAggregate(kind, tuple(members)) if members else None


def variable_embedded_aggregates(
    records: list[_Decl],
    variables: list[_Decl],
    bit_width: Callable[[dict[str, Any]], int | None],
) -> dict[int, EmbeddedAggregate]:
    """Match an inline record to its variable within the same declaration range."""
    candidates = [
        (entry, match.groups())
        for entry in variables
        if (
            match := _DIRECT_AGGREGATE.fullmatch(
                (entry.node.get("type") or {}).get("qualType", "")
            )
        )
    ]
    if not candidates:
        return {}
    tags: dict[tuple[str, str, int], list[tuple[int, dict[str, Any]]]] = defaultdict(
        list
    )
    for entry in records:
        node = entry.node
        tag = node.get("tagUsed")
        column = (node.get("loc") or {}).get("col")
        if (
            not node.get("name")
            and tag in ("struct", "union")
            and type(column) is int
            and (offset := _begin_offset(node)) is not None
        ):
            tags[entry.file, tag, column].append((offset, node))

    out = {}
    for entry, (tag, column_text) in candidates:
        start = _begin_offset(entry.node)
        end = (entry.node.get("loc") or {}).get("offset")
        if start is None or type(end) is not int:
            continue
        matches = [
            node
            for offset, node in tags.get((entry.file, tag, int(column_text)), ())
            if start <= offset < end
        ]
        if (
            len(matches) == 1
            and (shape := _read_members(matches[0], bit_width)) is not None
        ):
            out[id(entry.node)] = shape
    return out
