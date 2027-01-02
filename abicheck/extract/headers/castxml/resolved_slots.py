# SPDX-License-Identifier: Apache-2.0
"""The resolved type of each declaration slot in a CastXML document.

CastXML states every type as a graph of nodes, so the walk follows typedef and
elaborated nodes to the declared type and never compares names. The text is
:mod:`abicheck.model.resolved_type`'s.

CastXML drops an attribute written on a typedef. The preprocess pass records
which typedef statements spell one (:mod:`.typedef_attributes`); a walk through
such a typedef gives no answer, and neither does a walk through any typedef
when that record is absent. An alignment written as a number is listed on its
own. A sole vector_size is checked against the compiler's vector type.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

from ....model.resolved_type import (
    ALIGNMENT_SLOT,
    FIELD_SLOT,
    RETURN_SLOT,
    TAG_SLOT,
    TYPEDEF_SLOT,
    VARIABLE_SLOT,
    RType,
    Unresolved,
    arithmetic,
    array,
    function,
    leaf,
    member_pointer,
    parameter,
    parameter_slot,
    pointer,
    qualify,
    render,
    slot_key,
)
from ..vector_slot import vector_slot
from .abi_fundamental import castxml_abi_fundamental
from .calling_convention import native_calling_convention
from .context import FUNCTION_TAGS, CastxmlParserContext
from .location import decl_is_system_dependency, is_builtin_element, qualified_name
from .type_resolution import _array_bound, record_spelling, type_name
from .typedef_attributes import NO_TAG, UNREAD, stated_alignment, stated_vector_size
from .typedef_named_tags import UNTAGGED
from .unnamed_records import record_field_elements

__all__ = ["resolved_slot_types"]

_POINTERS = {"PointerType": "*", "ReferenceType": "&", "RValueReferenceType": "&&"}
_RECORDS = ("Struct", "Class", "Union")
_TAGS = {
    "Struct": "struct",
    "Class": "class",
    "Union": "union",
    "Enumeration": "enum",
}
_MAX_DEPTH = 40
#: A name Clang makes from a source position.
_PLACE = re.compile(r"\((?:unnamed|lambda|anonymous (?!namespace\)))")


class _Resolver:
    def __init__(self, ctx: CastxmlParserContext) -> None:
        self.ctx = ctx
        self.memo: dict[str, RType | None] = {}
        self.attributed = ctx.typedef_attributes
        #: An unnamed tag's name for linkage: the typedef its body declares.
        self.linkage_names: dict[str, Any] = {}
        for el in ctx.typedef_els:
            target = ctx.resolve(el.get("type", ""))
            while target is not None and target.tag == "ElaboratedType":
                target = ctx.resolve(target.get("type", ""))
            if target is not None and not target.get("name"):
                self.linkage_names.setdefault(target.get("id", ""), el)
        #: In C, ``struct X`` and ``typedef struct {...} X`` are two types.
        self.tags = {
            (el.get("context"), el.get("name"))
            for el in (*ctx.record_els, *ctx.enum_els)
            if el.get("name")
        }

    def type_of(self, type_id: str, depth: int = 0) -> RType:
        if type_id in self.memo:
            known = self.memo[type_id]
            if known is None:
                raise Unresolved
            return known
        # A cycle meets this entry and stops.
        self.memo[type_id] = None
        known = self.memo[type_id] = self._type_of(type_id, depth)
        return known

    def _type_of(self, type_id: str, depth: int) -> RType:
        el = self.ctx.resolve(type_id)
        if el is None or depth > _MAX_DEPTH:
            raise Unresolved
        tag = el.tag
        inner = el.get("type", "")
        if tag == "FundamentalType":
            name = el.get("name", "")
            return arithmetic(name) or leaf(name)
        if tag in _RECORDS or tag == "Enumeration":
            return self._tag(el, depth)
        if tag == "ElaboratedType":
            return self.type_of(inner, depth + 1)
        if tag == "Typedef":
            return self._alias(el, inner, depth)
        if tag == "CvQualifiedType":
            return qualify(
                self.type_of(inner, depth + 1),
                *(q for q in ("const", "volatile") if el.get(q) == "1"),
            )
        if tag in _POINTERS:
            target = self.ctx.resolve(inner)
            if target is not None and target.tag == "MethodType":
                return member_pointer(
                    self._owner(target, depth), self.type_of(inner, depth + 1)
                )
            return pointer(self.type_of(inner, depth + 1), _POINTERS[tag])
        if tag == "ArrayType":
            return array(self.type_of(inner, depth + 1), _array_bound(el)[1:-1])
        if tag == "OffsetType":
            return member_pointer(
                self._owner(el, depth), self.type_of(inner, depth + 1)
            )
        if tag == "FunctionType" or (tag == "MethodType" and el.get("ref_qualifier")):
            return self._function(el, depth)
        # CastXML writes ``int (C::*)() &`` like ``int (C::*)()``.
        raise Unresolved

    def _owner(self, el: Any, depth: int) -> str:
        return render(self.type_of(el.get("basetype", ""), depth + 1))

    def _path(self, el: Any, name: str) -> str:
        """*name* below every enclosing scope, inline namespaces included.

        The names are the document's own: the snapshot's fuller spelling adds
        the defaulted template arguments Clang happened to print, which differ
        between two headers naming one type."""
        parts = [name]
        context = self.ctx.resolve(el.get("context", ""))
        while context is not None and context.get("name") != "::":
            scope = context.get("name") or ""
            if not scope and context.tag == "Namespace":
                scope = "(anonymous namespace)"
            elif not scope:
                named = self.linkage_names.get(context.get("id", ""))
                scope = "" if named is None else named.get("name", "")
            parts.insert(0, scope)
            context = self.ctx.resolve(context.get("context", ""))
        path = "::".join(parts)
        if not all(parts) or _PLACE.search(path):
            raise Unresolved
        return path

    def _tag(self, el: Any, depth: int) -> RType:
        name = el.get("name") or ""
        if name:
            return leaf(self._path(el, name))
        named = self.linkage_names.get(el.get("id", ""))
        if named is not None:
            if (named.get("context"), named.get("name")) in self.tags:
                raise Unresolved
            return leaf(self._path(named, named.get("name", "")))
        if el.get("incomplete") == "1":
            raise Unresolved
        if el.tag == "Enumeration":
            # By its size: another enumerator leaves the type alone.
            return leaf(f"enum[{el.get('size') or '?'}]")
        members = [
            f"{f.get('name', '')}:{f.get('bits', '')}:"
            f"{render(self.type_of(f.get('type', ''), depth + 1))};"
            for f in record_field_elements(self.ctx, el)
        ]
        shape = f"{el.get('size', '')}/{el.get('align', '')}"
        kind = "union" if el.tag == "Union" else "struct"
        return leaf(f"{kind}[{shape}]{{{''.join(members)}}}")

    def _alias(self, el: Any, inner: str, depth: int) -> RType:
        if self.attributed is None:
            raise Unresolved
        mark = self.attributed.get(el.get("id", ""))
        if size := stated_vector_size(mark):
            # CastXML can supply a native vector or an unimplemented node
            # joined to Clang. In either case require the complete vector
            # spelling, including element type, and the exact byte count.
            fact = castxml_abi_fundamental(self.ctx, inner)
            if fact is None or not fact.lanes or fact.size != size:
                raise Unresolved
            spelling = type_name(self.ctx, inner)
            suffix = f" __attribute__((vector_size({size})))"
            if not spelling.endswith(suffix):
                raise Unresolved
            return vector_slot(spelling.removesuffix(suffix), fact.lanes)
        target = self.type_of(inner, depth + 1)
        if mark == "convention":
            # The convention must have reached the function type.
            if "__attribute__" not in render(target):
                raise Unresolved
        elif mark is not None:
            raise Unresolved
        return target

    def _function(self, el: Any, depth: int) -> RType:
        parameters = [
            self.type_of(a.get("adjusted_type") or a.get("type", ""), depth + 1)
            for a in el
            if a.tag == "Argument"
        ]
        convention = (
            native_calling_convention(el)
            or (el.get("attributes") or "").strip()
            or self.ctx.function_type_cc.get(el.get("id", ""), "")
        )
        suffix = "".join(f" {q}" for q in ("const", "volatile") if el.get(q) == "1")
        suffix += {"lvalue": " &", "rvalue": " &&"}.get(el.get("ref_qualifier", ""), "")
        if convention:
            suffix += f" __attribute__(({convention}))"
        return function(
            self.type_of(el.get("returns", ""), depth + 1),
            parameters,
            any(child.tag == "Ellipsis" for child in el),
            suffix,
        )


def _fields(ctx: CastxmlParserContext, record: Any, depth: int = 0) -> Iterator[Any]:
    """A record's named fields, those of unnamed members included."""
    for field in record_field_elements(ctx, record):
        if field.get("name"):
            yield field
        elif depth < 16:
            member = ctx.resolve(field.get("type", ""))
            if member is not None and member.tag in ("Struct", "Union"):
                yield from _fields(ctx, member, depth + 1)


def _foreign(ctx: CastxmlParserContext, el: Any) -> bool:
    return is_builtin_element(ctx, el) or decl_is_system_dependency(ctx, el)


def _slots(ctx: CastxmlParserContext, resolver: _Resolver) -> Iterator[tuple[str, str]]:
    """``(slot key, type id)`` of every declaration the library owns."""
    for el in ctx.function_els:
        symbol = el.get("mangled") or el.get("name")
        if el.tag not in FUNCTION_TAGS or not symbol or _foreign(ctx, el):
            continue
        if el.get("returns"):
            yield slot_key(RETURN_SLOT, symbol), el.get("returns", "")
        for i, arg in enumerate(a for a in el if a.tag == "Argument"):
            yield slot_key(parameter_slot(i), symbol), arg.get("type", "")
    for el in ctx.variable_els:
        symbol = el.get("mangled") or el.get("name")
        if symbol and not _foreign(ctx, el):
            yield slot_key(VARIABLE_SLOT, symbol), el.get("type", "")
    for el in ctx.record_els:
        named = resolver.linkage_names.get(el.get("id", ""))
        name = el.get("name") or (named.get("name") if named is not None else "")
        if not name or _foreign(ctx, el):
            continue
        owner = record_spelling(ctx, el, name)
        for field in _fields(ctx, el):
            yield (
                slot_key(FIELD_SLOT, owner, field.get("name", "")),
                field.get("type", ""),
            )
    for el in ctx.typedef_els:
        if resolver.attributed is None or el.get("id") in resolver.attributed:
            continue
        if el.get("name") and not _foreign(ctx, el):
            yield slot_key(TYPEDEF_SLOT, qualified_name(ctx, el)), el.get("type", "")


def _own_tag(ctx: CastxmlParserContext, alias: Any) -> str | None:
    """``struct T`` or ``struct``: see ``TAG_SLOT``. ``None`` for another type."""
    target = ctx.resolve(alias.get("type", ""))
    while target is not None and target.tag in ("ElaboratedType", "CvQualifiedType"):
        target = ctx.resolve(target.get("type", ""))
    if target is None or target.tag not in _TAGS:
        return None
    name = "" if target.get(UNTAGGED) else target.get("name") or ""
    if target.tag == "Enumeration" and name:
        if ctx.typedef_attributes is None:
            return None  # only the source shows it
        mark = ctx.typedef_attributes.get(target.get("id", ""))
        if mark == UNREAD:
            return None
        name = "" if mark == NO_TAG else name
    if name not in ("", alias.get("name")):
        return None
    return f"{_TAGS[target.tag]} {name}".rstrip()


def resolved_slot_types(ctx: CastxmlParserContext) -> dict[str, str]:
    """The table ``AbiSnapshot.resolved_slot_types`` stores."""
    resolver = _Resolver(ctx)
    table: dict[str, str] = {}
    conflicts: set[str] = set()
    for el in ctx.typedef_els:
        aligned = stated_alignment((resolver.attributed or {}).get(el.get("id", "")))
        if not aligned or not el.get("name") or _foreign(ctx, el):
            continue
        key, bits = slot_key(ALIGNMENT_SLOT, qualified_name(ctx, el)), str(aligned * 8)
        if table.setdefault(key, bits) != bits:
            conflicts.add(key)
    for el in ctx.typedef_els:
        if el.get("name") and not _foreign(ctx, el) and (tag := _own_tag(ctx, el)):
            key = slot_key(TAG_SLOT, qualified_name(ctx, el))
            if table.setdefault(key, tag) != tag:
                conflicts.add(key)
    for key, type_id in _slots(ctx, resolver):
        try:
            rtype = resolver.type_of(type_id)
        except Unresolved:
            conflicts.add(key)
            continue
        text = render(parameter(rtype) if key.startswith("param") else rtype)
        if table.setdefault(key, text) != text:
            conflicts.add(key)
    return {key: text for key, text in table.items() if key not in conflicts}
