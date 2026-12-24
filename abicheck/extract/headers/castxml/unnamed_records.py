# SPDX-License-Identifier: Apache-2.0
"""Unnamed records that a field or variable declares as its own type.

``struct { int x; int y; } s;`` gives ``s`` a type without a name, so nothing
else in the snapshot can hold its layout. The declarator owns it, also as an
array element and inside another unnamed record.
"""

from __future__ import annotations

import re
from typing import Any

from ....model.entities import EmbeddedAggregate, EmbeddedAggregateMember
from ...nested_aggregate import nested_member_type
from .context import CastxmlParserContext
from .type_resolution import type_name

_MAX_DEPTH = 16
_TRANSPARENT = ("CvQualifiedType", "ElaboratedType", "ArrayType")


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


def owned_aggregate(
    ctx: CastxmlParserContext, type_id: str, owner_id: str | None, depth: int = 0
) -> EmbeddedAggregate | None:
    """The unnamed record *type_id* reaches without a name or a pointer."""
    tag = ctx.id_map.get(type_id)
    seen: set[str] = set()
    while tag is not None and tag.tag in _TRANSPARENT:
        target = tag.get("type", "")
        if target in seen:
            return None
        seen.add(target)
        tag = ctx.id_map.get(target)
    if (
        tag is None
        or depth >= _MAX_DEPTH
        or tag.tag not in ("Struct", "Union")
        or tag.get("name")
        or tag.get("incomplete") == "1"
        or tag.get("context") != owner_id
    ):
        return None
    fields = record_field_elements(ctx, tag)
    if not fields or any(not item.get("name") for item in fields):
        return None
    members = []
    for item in fields:
        spelled = type_name(ctx, item.get("type", ""))
        inner = owned_aggregate(ctx, item.get("type", ""), tag.get("id"), depth + 1)
        if inner is not None:
            spelled = nested_member_type(
                inner, "".join(re.findall(r"\[\w*\]", spelled))
            )
        if not spelled or "?" in spelled:
            return None
        members.append(
            EmbeddedAggregateMember(
                item.get("name"), spelled, parse_bitfield_bits(item.get("bits"))[0]
            )
        )
    return EmbeddedAggregate(tag.tag.lower(), tuple(members))
