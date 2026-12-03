# SPDX-License-Identifier: Apache-2.0
"""Join terminal callable pointer alias qualifiers by scoped declaration."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..clang.callable_alias_types import (
    callable_pointer_prototype,
    callable_pointer_qualifiers,
    named_aliases,
)

if TYPE_CHECKING:
    from xml.etree.ElementTree import Element


_XML_SCOPES = {"Namespace", "Class", "Struct", "Union"}
_XML_TARGET_KIND = {"FunctionType": "PointerType", "MethodType": "MemberPointerType"}
_SUFFIXES = {"", " &", " &&", " noexcept", " & noexcept", " && noexcept"}


def _xml_scope(el: Element, index: dict[str, Element]) -> tuple[str, ...] | None:
    names: list[str] = []
    parent_id = el.get("context", "")
    seen: set[str] = set()
    while parent_id and parent_id not in seen:
        seen.add(parent_id)
        parent = index.get(parent_id)
        if parent is None or parent.tag not in _XML_SCOPES:
            return None
        name = parent.get("name", "")
        if parent.tag == "Namespace" and name == "::":
            return tuple(reversed(names))
        if not name or "<" in name:
            return None
        names.append(name)
        parent_id = parent.get("context", "")
    return None


def _xml_target_kind(el: Element, index: dict[str, Element]) -> str | None:
    type_id = el.get("type", "")
    seen: set[str] = set()
    pointer = index.get(type_id)
    while pointer is not None and pointer.tag in {"Typedef", "CvQualifiedType"}:
        if type_id in seen:
            return None
        seen.add(type_id)
        type_id = pointer.get("type", "")
        pointer = index.get(type_id)
    if pointer is None or pointer.tag != "PointerType":
        return None
    target = index.get(pointer.get("type", ""))
    return _XML_TARGET_KIND.get(target.tag) if target is not None else None


def callable_alias_candidates(
    root: Element, local_ids: set[str | None]
) -> dict[tuple[str, ...], tuple[str, str]]:
    """Map each unambiguous alias name to its local CastXML declaration ID and shape."""
    if root.find("MethodType") is None and root.find("FunctionType") is None:
        return {}
    index = {el.get("id", ""): el for el in root if el.get("id")}
    seen: set[tuple[str, ...]] = set()
    candidates: dict[tuple[str, ...], tuple[str, str]] = {}
    for el in root.iter("Typedef"):
        name, identity = el.get("name"), el.get("id")
        if not name or not identity:
            continue
        scope = _xml_scope(el, index)
        if scope is None:
            continue
        key = (*scope, name)
        if key in seen:
            candidates.pop(key, None)
        elif el.get("file") in local_ids:
            kind = _xml_target_kind(el, index)
            if kind is not None:
                candidates[key] = (identity, kind)
        seen.add(key)
    return candidates


def _resolved_suffix(node: dict[str, Any], pointer_kind: str) -> str | None:
    callable_type = callable_pointer_prototype(node)
    if callable_type is None or callable_type[0] != pointer_kind:
        return None
    proto = callable_type[1]
    if proto.get("cc") != "cdecl":
        return None
    qualifiers = callable_pointer_qualifiers(proto)
    return qualifiers.suffix if qualifiers is not None else None


def resolve_callable_alias_suffixes(
    root: dict[str, Any], candidates: dict[tuple[str, ...], tuple[str, str]]
) -> dict[str, str]:
    if not candidates:
        return {}
    seen: set[str] = set()
    values: dict[str, str] = {}
    for key, node in named_aliases(root):
        candidate = candidates.get(key)
        if candidate is None:
            continue
        identity, pointer_kind = candidate
        if identity in seen:
            values.pop(identity, None)
        elif (suffix := _resolved_suffix(node, pointer_kind)) is not None:
            values[identity] = suffix
        seen.add(identity)
    return values


def decode_callable_alias_suffixes(payload: Any) -> dict[str, str] | None:
    if isinstance(payload, dict) and all(
        isinstance(key, str) and isinstance(value, str) and value in _SUFFIXES
        for key, value in payload.items()
    ):
        return payload
    return None
