# SPDX-License-Identifier: Apache-2.0
"""``AbiSnapshot.resolved_slot_types`` of a header parse, for either frontend."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Protocol, cast
from xml.etree.ElementTree import Element

from ...model import EnumType, RecordType, ScopeOrigin
from ...model.resolved_type import FIELD_SLOT, slot_key
from ..builtin_abi import BuiltinAbi, builtin_type_fact
from ..declaration_provenance import classify_origin, is_system_header
from .castxml.context import CastxmlParserContext
from .castxml.resolved_slots import resolved_slot_types as castxml_slot_types
from .clang.ast_inner import ast_inner
from .clang.resolved_slots import resolved_slot_types as clang_slot_types

__all__ = ["header_resolved_slots", "state_enum_field_facts"]


class _CastxmlParse(Protocol):
    """What only the CastXML parser carries."""

    _ctx: CastxmlParserContext


class _ClangParse(Protocol):
    """What only the clang parser carries: its walk of the AST.

    Read directly, so a renamed attribute fails instead of reading as empty."""

    builtin_abi: BuiltinAbi | None
    _functions: list[Any]
    _variables: list[Any]
    _records: list[Any]
    _explicit_specializations: list[Any]
    _typedefs: list[Any]


def _template_enum_fields(
    parser: _ClangParse, underlying: Mapping[str, str]
) -> dict[tuple[str, str, str], str]:
    """Explicit enum fields that Clang resolves in the pattern itself.

    A dependent scope normally prevents slot lookup. For an elaborated enum
    type the AST can already give the fully qualified tag. Keep the written
    spelling in the key and decline conflicting definitions. LazyMembers will
    copy the fact only after checking the instantiated layout.
    """
    tags: dict[tuple[str, str, str], str] = {}
    for entry in parser._records:
        if not entry.in_template or not entry.node.get("name"):
            continue
        owner = "::".join((*entry.scope, entry.node["name"]))
        for child in ast_inner(entry.node):
            if child.get("kind") != "FieldDecl" or not child.get("name"):
                continue
            info = child.get("type") or {}
            text = info.get("qualType", "")
            keyword, _, name = text.partition(" ")
            if keyword != "enum" or not name:
                continue
            canonical = info.get("desugaredQualType", "")
            key = (owner, child["name"], text)
            if (
                canonical not in underlying
                or tags.setdefault(key, canonical) != canonical
            ):
                tags[key] = ""
    return tags


def state_enum_field_facts(
    parser: object,
    producer: str,
    types: Iterable[RecordType],
    enums: Iterable[EnumType],
    slots: Mapping[str, str] | None,
) -> None:
    """Give each enum-typed field the fact of the enum's underlying type.

    CastXML and DWARF state it; Clang's field text names only the enum, so the
    slot's resolved type finds it here."""
    if producer != "clang" or slots is None:
        return
    abi = cast(_ClangParse, parser).builtin_abi
    if abi is None:
        return
    underlying = {e.qualified_name or e.name: e.underlying_type for e in enums}
    if not underlying:
        return
    patterns = _template_enum_fields(cast(_ClangParse, parser), underlying)
    for record in types:
        owner = record.qualified_name or record.name
        for field in record.fields:
            if field.type_abi_fact is not None:
                continue
            text = slots.get(slot_key(FIELD_SLOT, owner, field.name), "")
            if not text and record.is_template_pattern:
                text = patterns.get((owner, field.name, field.type), "")
            text = text.removesuffix(" volatile").removesuffix(" const")
            fact = builtin_type_fact(underlying.get(text, "?"), abi)
            if fact is not None:
                field.type_abi_fact = fact


def _platform_convention(triple: str | None) -> str:
    """The convention a plain x86-64 declaration already has."""
    if not triple or not triple.startswith(("x86_64", "amd64")):
        return ""
    return "ms_abi" if "windows" in triple or "mingw" in triple else "sysv_abi"


def header_resolved_slots(parser: object, producer: str) -> dict[str, str] | None:
    root = getattr(parser, "_root", None)
    if producer == "castxml" and isinstance(root, Element):
        return castxml_slot_types(cast(_CastxmlParse, parser)._ctx)
    if producer != "clang" or not isinstance(root, dict):
        return None
    headers = getattr(parser, "_pub_header_segs", [])
    directories = getattr(parser, "_pub_dir_segs", [])
    have_public_set = bool(getattr(parser, "_have_public_set", False))
    verdicts: dict[str, bool] = {}

    def foreign(file: str) -> bool:
        if file not in verdicts:
            verdicts[file] = not file or (
                have_public_set
                and is_system_header(file)
                and classify_origin(file, headers, directories, have_public_set=True)
                is not ScopeOrigin.PUBLIC_HEADER
            )
        return verdicts[file]

    walked = cast(_ClangParse, parser)
    triple = getattr(parser, "_target_triple", None)
    return clang_slot_types(
        root,
        walked._functions,
        walked._variables,
        [
            *((entry, "") for entry in walked._records),
            *walked._explicit_specializations,
        ],
        walked._typedefs,
        foreign,
        _platform_convention(triple),
        target_triple=triple,
    )
