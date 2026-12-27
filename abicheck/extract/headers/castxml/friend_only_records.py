# SPDX-License-Identifier: Apache-2.0
"""The classes of a CastXML document that only a friend declaration names.

``friend class C;`` makes ``C`` a class of the enclosing namespace that lookup
does not find until a declaration of its own is seen ([namespace.memdef]), so
no caller can spell it. CastXML writes it as an incomplete record like
``class C;``, but the namespace does not list it among its ``members``, and
nothing except the class that befriends it refers to it.
"""

from __future__ import annotations

from xml.etree.ElementTree import Element

from .context import CastxmlParserContext

__all__ = ["friend_only_records"]

_RECORDS = ("Struct", "Class", "Union")


def friend_only_records(ctx: CastxmlParserContext) -> frozenset[str]:
    """Element ids of the records only a friend declaration introduces."""
    befriended = {
        _named(ctx, friend)
        for record in ctx.record_els
        for friend in record.get("befriending", "").split()
    }
    found = {
        friend for friend in befriended if _is_unlisted(ctx, ctx.id_map.get(friend))
    }
    if not found:
        return frozenset()
    referenced = {
        element.get(attribute, "")
        for element in ctx.root.iter()
        # The friend declaration's own ``class C`` is written as one of these.
        if element.tag != "ElaboratedType"
        for attribute in ("type", "returns", "basetype")
    }
    return frozenset(found - {_named(ctx, name) for name in referenced})


def _named(ctx: CastxmlParserContext, identity: str) -> str:
    """The id of the type an elaborated spelling names, or *identity* itself."""
    element = ctx.id_map.get(identity)
    if element is not None and element.tag == "ElaboratedType":
        return str(element.get("type", ""))
    return identity


def _is_unlisted(ctx: CastxmlParserContext, element: Element | None) -> bool:
    if (
        element is None
        or element.tag not in _RECORDS
        or element.get("incomplete") != "1"
    ):
        return False
    scope = ctx.id_map.get(element.get("context", ""))
    members = scope.get("members") if scope is not None else None
    # A document without the list does not say how the class was declared.
    return members is not None and element.get("id") not in members.split()
