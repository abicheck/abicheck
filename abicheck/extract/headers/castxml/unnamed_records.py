# SPDX-License-Identifier: Apache-2.0
"""Unnamed records that a field or variable declares as its own type.

``struct { int x; int y; } s;`` gives ``s`` a type without a name, so nothing
else in the snapshot can hold its layout. The declarator owns it, also as an
array element and inside another unnamed record.
"""

from __future__ import annotations

import re
from typing import Any

from ....model.aggregate_spelling import UNNAMED_ENUM, anonymous_member_name
from ....model.entities import EmbeddedAggregate, EmbeddedAggregateMember
from ...nested_aggregate import declarator, nested_member_type
from .context import CastxmlParserContext
from .type_resolution import type_name, underlying_type_name

_MAX_DEPTH = 16
_TRANSPARENT = (
    "CvQualifiedType",
    "ElaboratedType",
    "ArrayType",
    "PointerType",
    "ReferenceType",
    "RValueReferenceType",
)


def parse_bitfield_bits(bits_raw: str | None) -> tuple[int | None, bool]:
    try:
        bitfield_bits = int(bits_raw) if bits_raw is not None else None
    except ValueError:
        return (None, False)
    return (bitfield_bits, bitfield_bits is not None)


def record_field_elements(ctx: CastxmlParserContext, el: Any) -> list[Any]:
    """Read fields given as child elements or member IDs."""
    inline = [child for child in el if child.tag == "Field"]
    if inline:
        return inline
    return [
        member
        for mid in el.get("members", "").split()
        if (member := ctx.id_map.get(mid)) is not None and member.tag == "Field"
    ]


def _reached(ctx: CastxmlParserContext, type_id: str) -> Any | None:
    """The tag *type_id* declares, through whatever a declarator puts around it.

    A typedef is not followed: that name is the type's own.
    """
    tag = ctx.id_map.get(type_id)
    seen: set[str] = set()
    while tag is not None and tag.tag in _TRANSPARENT:
        target = tag.get("type", "")
        if target in seen:
            return None
        seen.add(target)
        tag = ctx.id_map.get(target)
    return tag


def member_spelling(
    ctx: CastxmlParserContext, type_id: str, owner_id: str | None, depth: int = 0
) -> str:
    """The type of a member of an unnamed record; empty when it is not known."""
    spelled = type_name(ctx, type_id)
    inner = owned_aggregate(ctx, type_id, owner_id, depth)
    if inner is not None:
        return nested_member_type(inner, declarator(spelled))
    tag = _reached(ctx, type_id)
    if tag is not None and not tag.get("name"):
        if tag.tag == "Enumeration":
            return UNNAMED_ENUM + declarator(spelled)
        if tag.tag in ("Struct", "Union"):
            return ""
    return "" if "?" in spelled else spelled


def typedef_target(ctx: CastxmlParserContext, type_id: str, depth: int = 0) -> str:
    """The type a typedef stands for, through any typedef in between.

    One that reaches an unnamed type through a declarator is spelled by what
    that type holds: nothing else in the snapshot records it.
    """
    spelled = underlying_type_name(ctx, type_id, depth)
    if re.search(r"\w", re.sub(r"\[\w*\]", "", spelled)) or not declarator(spelled):
        return spelled
    seen: set[str] = set()
    el = ctx.id_map.get(type_id)
    while el is not None and el.tag in ("Typedef", "ElaboratedType"):
        if type_id in seen:
            return spelled
        seen.add(type_id)
        type_id = el.get("type", "")
        el = ctx.id_map.get(type_id)
    tag = _reached(ctx, type_id)
    owner = tag.get("context") if tag is not None else None
    return member_spelling(ctx, type_id, owner) or spelled


def owned_aggregate(
    ctx: CastxmlParserContext, type_id: str, owner_id: str | None, depth: int = 0
) -> EmbeddedAggregate | None:
    """The unnamed record *type_id* reaches without a name."""
    tag = _reached(ctx, type_id)
    if (
        tag is None
        or depth >= _MAX_DEPTH
        or tag.tag not in ("Struct", "Union")
        or tag.get("name")
        or tag.get("incomplete") == "1"
        or tag.get("context") != owner_id
    ):
        return None
    members = []
    anonymous = 0
    for item in record_field_elements(ctx, tag):
        name = item.get("name")
        bits = parse_bitfield_bits(item.get("bits"))[0]
        if not name:
            if bits is not None:
                continue  # Padding. It is not a member, and DWARF omits it.
            anonymous += 1
            name = anonymous_member_name(anonymous)
        spelled = member_spelling(ctx, item.get("type", ""), tag.get("id"), depth + 1)
        if not spelled:
            return None
        members.append(EmbeddedAggregateMember(name, spelled, bits))
    return EmbeddedAggregate(tag.tag.lower(), tuple(members)) if members else None


def embedded_aggregates(
    ctx: CastxmlParserContext, record: Any, depth: int = 0
) -> dict[str, EmbeddedAggregate]:
    """The unnamed records of *record*'s members, the injected ones included."""
    found: dict[str, EmbeddedAggregate] = {}
    for field in record_field_elements(ctx, record):
        name, type_id = field.get("name"), field.get("type", "")
        if name:
            shape = owned_aggregate(ctx, type_id, record.get("id"))
            if shape is not None:
                found[name] = shape
            continue
        tag = ctx.resolve(type_id)
        if (
            depth < _MAX_DEPTH
            and tag is not None
            and tag.tag in ("Struct", "Union")
            and not tag.get("name")
            and tag.get("context") == record.get("id")
        ):
            found.update(embedded_aggregates(ctx, tag, depth + 1))
    return found
