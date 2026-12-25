# SPDX-License-Identifier: Apache-2.0
"""``AbiSnapshot.resolved_slot_types`` of a header parse, for either frontend."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from xml.etree.ElementTree import Element

from ...model import EnumType, RecordType, ScopeOrigin
from ...model.resolved_type import FIELD_SLOT, slot_key
from ..builtin_abi import builtin_type_fact
from ..declaration_provenance import classify_origin, is_system_header
from .castxml.context import CastxmlParserContext
from .castxml.resolved_slots import resolved_slot_types as castxml_slot_types
from .clang.resolved_slots import resolved_slot_types as clang_slot_types

__all__ = ["header_resolved_slots", "state_enum_field_facts"]


def state_enum_field_facts(
    parser: object,
    types: Iterable[RecordType],
    enums: Iterable[EnumType],
    slots: Mapping[str, str] | None,
) -> None:
    """Give each enum-typed field the fact of the enum's underlying type.

    CastXML and DWARF state it; Clang's field text names only the enum, so the
    slot's resolved type finds it here."""
    abi = getattr(parser, "builtin_abi", None)
    if not slots or abi is None:
        return
    underlying = {e.qualified_name or e.name: e.underlying_type for e in enums}
    for record in types:
        owner = record.qualified_name or record.name
        for field in record.fields:
            if field.type_abi_fact is not None:
                continue
            text = slots.get(slot_key(FIELD_SLOT, owner, field.name), "")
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
        context = getattr(parser, "_ctx", None)
        if not isinstance(context, CastxmlParserContext):
            return None
        return castxml_slot_types(context)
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

    return clang_slot_types(
        root,
        getattr(parser, "_functions", ()),
        getattr(parser, "_variables", ()),
        [
            *((entry, "") for entry in getattr(parser, "_records", ())),
            *getattr(parser, "_explicit_specializations", ()),
        ],
        getattr(parser, "_typedefs", ()),
        foreign,
        _platform_convention(getattr(parser, "_target_triple", None)),
    )
