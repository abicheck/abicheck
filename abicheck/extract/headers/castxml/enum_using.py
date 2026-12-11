# SPDX-License-Identifier: Apache-2.0
"""Direct using-enum declarations and their competing bindings in CastXML."""

from __future__ import annotations

from collections import defaultdict
from xml.etree.ElementTree import Element

from ....model.enum_using_bindings import MEMBER_ACCESS, RECORD_KEY, RECORD_VALUE
from ..using_enum import EnumUsingRow, EnumUsingRows
from .context import CastxmlParserContext
from .location import decl_is_public, qualified_name, source_location

_RECORD_TAGS = {"Class", "Struct"}
_COMPETING_MEMBERS = {
    "Class",
    "Struct",
    "Union",
    "Enumeration",
    "Field",
    "Method",
    "OperatorMethod",
    "FunctionTemplate",
    "ClassTemplate",
    "TypeAliasTemplate",
    "Typedef",
    "Variable",
    "VarTemplate",
}


def enum_using_rows(ctx: CastxmlParserContext) -> EnumUsingRows:
    """Read complete public record scopes from XML that supports UsingEnum.

    A missing base or an unidentified competing using declaration leaves the
    scope to the existing Clang fallback.
    """
    version = ctx.root.get("format", "").split(".")
    if version[:1] != ["1"] or len(version) < 2 or not version[1].isdecimal():
        return {}
    if int(version[1]) < 5:
        return {}

    direct: dict[str, list[Element]] = defaultdict(list)
    for node in ctx.root.iterfind("UsingEnum"):
        direct[node.get("context", "")].append(node)

    def location(node: Element) -> str:
        return (source_location(ctx, node) or "").rpartition(":")[0]

    def read(node: Element, seen: frozenset[Element]) -> list[EnumUsingRow] | None:
        if (
            node in seen
            or len(seen) >= 32
            or node.tag not in _RECORD_TAGS
            or node.get("incomplete") == "1"
            or node.get("attributes", "").rsplit(" ", 1)[-1] == "final"
            or "members" not in node.attrib
        ):
            return None
        rows = [(RECORD_KEY, RECORD_VALUE, location(node))]
        for base in node.iterfind("Base"):
            parent = ctx.resolve(base.get("type", ""))
            inherited = read(parent, seen | {node}) if parent is not None else None
            if inherited is None:
                return None
            rows.extend((name, "", path) for name, _, path in inherited[1:])

        seen_imports = set()
        for entry in direct.get(node.get("id", ""), ()):
            enumeration = ctx.resolve(entry.get("type", ""))
            access = entry.get("access", "")
            path = location(entry)
            if (
                enumeration is None
                or enumeration.tag != "Enumeration"
                or access not in MEMBER_ACCESS
                or not path
            ):
                return None
            name = qualified_name(ctx, enumeration)
            if not name:
                return None
            for member in enumeration.iterfind("EnumValue"):
                if spelling := member.get("name"):
                    rows.append((spelling, f"{access}:{name}::{spelling}", path))
                    seen_imports.add(spelling)

        # CastXML describes the shadows of using-enum as EnumConstant stubs.
        # Other using imports can establish a second lookup path.
        using_ids = node.get("usings", "").split()
        if len(using_ids) != len(seen_imports) or any(
            (target := ctx.resolve(ident)) is None
            or target.get("kind") != "EnumConstant"
            for ident in using_ids
        ):
            return None

        for ident in node.get("members", "").split():
            member_node = ctx.resolve(ident)
            if member_node is None:
                return None
            member_name = member_node.get("name")
            if member_node.tag in _COMPETING_MEMBERS and member_name:
                rows.append((member_name, "", location(member_node)))
            if member_node.tag == "Field" and not member_name:
                return None  # injected fields need a separate lookup inventory
            if member_node.tag == "Enumeration" and member_node.get("scoped") != "1":
                rows.extend(
                    (spelling, "", location(member_node))
                    for value in member_node.iterfind("EnumValue")
                    if (spelling := value.get("name"))
                )
        return rows

    result: EnumUsingRows = {}
    for node in ctx.record_els:
        if (
            node.tag in _RECORD_TAGS
            and node.get("name")
            and node.get("instantiation") in (None, "explicit-specialization")
            and decl_is_public(ctx, node)
            and (bindings := read(node, frozenset())) is not None
        ):
            name = node.get("canonical_name") or qualified_name(ctx, node)
            result[name] = bindings
    return result
