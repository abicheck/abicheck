# SPDX-License-Identifier: Apache-2.0
"""Read unnamed records attached to named declarators or injected fields."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, Any

from ....model.aggregate_spelling import anonymous_member_name
from ....model.entities import EmbeddedAggregate, EmbeddedAggregateMember
from ...nested_aggregate import declarator, nested_member_type, unnamed_enum_type
from .ast_inner import ast_inner

if TYPE_CHECKING:
    from .context import _Decl

# The tag the declaration writes, then only what a declarator adds around it: a
# function that returns the tag is a type of its own.
_OWNED_AGGREGATE = re.compile(
    r"(?:(?:const|volatile) )*(?P<tag>struct|union) (?:.+::)?"
    r"\(unnamed(?: (?P=tag))? at .+:\d+:(?P<column>\d+)\)"
    r"(?:\s|[*&]|\[\w*\]|\([*&]+\)|const|volatile|(?:__)?restrict)*"
)


_MAX_DEPTH = 16
BitWidth = Callable[[dict[str, Any]], "int | None"]


def _begin_offset(node: dict[str, Any]) -> int | None:
    offset = (node.get("range") or {}).get("begin", {}).get("offset")
    return offset if type(offset) is int else None


def record_embedded_aggregates(
    node: dict[str, Any], bit_width: BitWidth, depth: int = 0
) -> dict[str, EmbeddedAggregate] | None:
    """The unnamed records of *node*'s members, the injected ones included."""
    embedded: dict[str, EmbeddedAggregate] = {}
    for field, tag in _fields_and_unnamed_tags(node):
        if tag is None:
            continue
        name = field.get("name")
        if name:
            if (shape := _owned(field, tag, bit_width, depth)) is not None:
                embedded[name] = shape
        elif field.get("isImplicit") and depth < _MAX_DEPTH:
            inner = record_embedded_aggregates(tag, bit_width, depth + 1)
            embedded.update(inner or {})
    return embedded or None


def record_anonymous_aggregates(
    node: dict[str, Any], bit_width: BitWidth, injected: set[str]
) -> dict[str, EmbeddedAggregate] | None:
    """The groups in which *node*'s anonymous members inject their own."""
    found: dict[str, EmbeddedAggregate] = {}
    for field, tag in _fields_and_unnamed_tags(node):
        if tag is None or field.get("name") or not field.get("isImplicit"):
            continue
        groups = _read_injected_groups(tag, bit_width)
        if groups is not None:
            outer, nested = groups
            if {member.name for member in outer.members} <= injected:
                found.update(_name_groups(outer, nested))
    return found or None


def _owned(
    field: dict[str, Any], tag: dict[str, Any], bit_width: BitWidth, depth: int
) -> EmbeddedAggregate | None:
    """The unnamed record *tag* when the type of *field* reaches it."""
    match = _OWNED_AGGREGATE.fullmatch((field.get("type") or {}).get("qualType") or "")
    if match is None:
        return None
    shape = _read_members(tag, bit_width, depth + 1)
    return shape if shape is not None and match["tag"] == shape.kind else None


def _is_unnamed_record(node: Any) -> bool:
    return (
        isinstance(node, dict)
        and node.get("kind") in ("RecordDecl", "CXXRecordDecl")
        and not node.get("name")
    )


def _fields_and_unnamed_tags(
    node: dict[str, Any],
) -> Iterator[tuple[dict[str, Any], dict[str, Any] | None]]:
    tags: dict[int, dict[str, Any] | None] = {}
    for child in ast_inner(node):
        if not isinstance(child, dict):
            continue
        kind = child.get("kind")
        if _is_unnamed_record(child):
            if (offset := _begin_offset(child)) is not None:
                tags[offset] = None if offset in tags else child
        elif kind == "FieldDecl":
            yield child, _tag_of(child, tags)


def _tag_of(
    field: dict[str, Any], tags: dict[int, dict[str, Any] | None]
) -> dict[str, Any] | None:
    """The tag written between the start of *field*'s declaration and its name.

    Qualifiers may stand before the tag: ``const struct { int x; } s;``.
    """
    start = _begin_offset(field)
    if start is None:
        return None
    if start in tags:
        return tags[start]
    end = (field.get("loc") or {}).get("offset")
    if type(end) is not int:
        return None
    written = [tag for offset, tag in tags.items() if start < offset < end]
    return written[0] if len(written) == 1 else None


def _name_groups(
    outer: EmbeddedAggregate, nested: dict[str, EmbeddedAggregate]
) -> dict[str, EmbeddedAggregate]:
    # A member name anchors each group. The path distinguishes a nested
    # group from an ancestor that injects all the same field names.
    anchor = min(member.name for member in outer.members)
    return {anchor: outer} | {f"{anchor}/{key}": shape for key, shape in nested.items()}


def _read_injected_groups(
    node: dict[str, Any], bit_width: BitWidth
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
    field: dict[str, Any], bit_width: BitWidth
) -> EmbeddedAggregateMember | None:
    name = field.get("name")
    info = field.get("type") or {}
    spelling = info.get("desugaredQualType") or info.get("qualType")
    width = bit_width(field) if field.get("isBitfield") else None
    if not name or not spelling or (field.get("isBitfield") and width is None):
        return None
    return EmbeddedAggregateMember(name, unnamed_enum_type(spelling), width)


def _read_members(
    node: dict[str, Any], bit_width: BitWidth, depth: int = 0
) -> EmbeddedAggregate | None:
    kind = node.get("tagUsed")
    if (
        kind not in ("struct", "union")
        or node.get("completeDefinition") is not True
        or depth > _MAX_DEPTH
    ):
        return None
    members: list[EmbeddedAggregateMember] = []
    anonymous = 0
    fields = list(_fields_and_unnamed_tags(node))
    held = {id(tag) for _, tag in fields}
    if any(_is_unnamed_record(c) and id(c) not in held for c in ast_inner(node)):
        return None  # A member that no field was read for.
    for field, tag in fields:
        if field.get("isImplicit") and not field.get("name"):
            shape = _read_members(tag, bit_width, depth + 1) if tag else None
            if shape is None:
                return None
            anonymous += 1
            member = EmbeddedAggregateMember(
                anonymous_member_name(anonymous), nested_member_type(shape), None
            )
        elif field.get("isBitfield") and not field.get("name"):
            continue  # Padding. It is not a member, and DWARF omits it.
        else:
            read = _read_member(field, bit_width)
            if read is None:
                return None
            member = read
            if tag is not None:
                shape = _owned(field, tag, bit_width, depth)
                if shape is not None:
                    written = declarator(field["type"]["qualType"])
                    member = read._replace(type=nested_member_type(shape, written))
        members.append(member)
    return EmbeddedAggregate(kind, tuple(members)) if members else None


def variable_embedded_aggregates(
    records: list[_Decl],
    variables: list[_Decl],
    bit_width: BitWidth,
) -> dict[int, EmbeddedAggregate]:
    """Match an inline record to its variable within the same declaration range."""
    candidates = [
        (entry, (match["tag"], match["column"]))
        for entry in variables
        if (
            match := _OWNED_AGGREGATE.fullmatch(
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
