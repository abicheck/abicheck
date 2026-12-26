# SPDX-License-Identifier: Apache-2.0
"""Join terminal callable pointer alias qualifiers by scoped declaration."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, TypedDict

from ..clang.callable_alias_types import (
    callable_pointer_prototype,
    callable_pointer_qualifiers,
    named_aliases,
)
from ..clang.nested_callable_aliases import (
    callable_type_names,
    member_callback_alias_type,
    nested_callable_signature,
    render_member_callback_alias,
)

if TYPE_CHECKING:
    from xml.etree.ElementTree import Element


_XML_SCOPES = {"Namespace", "Class", "Struct", "Union"}
_XML_TARGET_KIND = {"FunctionType": "PointerType", "MethodType": "MemberPointerType"}
_SUFFIXES = {"", " &", " &&", " noexcept", " & noexcept", " && noexcept"}


class CallableAliasEvidence(TypedDict):
    callable_alias_suffixes: dict[str, str]
    nested_callable_alias_signatures: dict[str, str]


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


def _xml_unwrap(type_id: str, index: dict[str, Element]) -> Element | None:
    seen: set[str] = set()
    pointer = index.get(type_id)
    while pointer is not None and pointer.tag in {"Typedef", "CvQualifiedType"}:
        if type_id in seen:
            return None
        seen.add(type_id)
        type_id = pointer.get("type", "")
        pointer = index.get(type_id)
    return pointer


def _xml_target_kind(el: Element, index: dict[str, Element]) -> str | None:
    pointer = _xml_unwrap(el.get("type", ""), index)
    if pointer is None:
        return None
    if pointer.tag == "OffsetType":
        field = _xml_unwrap(pointer.get("type", ""), index)
        if field is None or field.tag != "PointerType":
            return None
        target = _xml_unwrap(field.get("type", ""), index)
        return (
            "OffsetType"
            if target is not None and target.tag == "FunctionType"
            else None
        )
    if pointer.tag != "PointerType":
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


def resolve_callable_alias_evidence(
    root: dict[str, Any],
    candidates: dict[tuple[str, ...], tuple[str, str]],
    *,
    include_plain: bool = False,
) -> CallableAliasEvidence:
    evidence = CallableAliasEvidence(
        callable_alias_suffixes={}, nested_callable_alias_signatures={}
    )
    if not candidates:
        return evidence
    seen: set[str] = set()
    suffixes = evidence["callable_alias_suffixes"]
    signatures = evidence["nested_callable_alias_signatures"]
    named_types = None
    for key, node in named_aliases(root, inline_namespaces=False):
        candidate = candidates.get(key)
        if candidate is None:
            continue
        identity, pointer_kind = candidate
        if identity in seen:
            suffixes.pop(identity, None)
            signatures.pop(identity, None)
        elif pointer_kind == "OffsetType":
            if (member_callback := member_callback_alias_type(node)) is not None:
                if named_types is None:
                    named_types = callable_type_names(root)
                if (
                    signature := render_member_callback_alias(
                        member_callback, named_types
                    )
                ) is not None:
                    signatures[identity] = signature
        else:
            pointer = callable_pointer_prototype(node)
            if (
                pointer is not None
                and pointer[0] == pointer_kind
                and pointer[1].get("cc") == "cdecl"
                and (qualifiers := callable_pointer_qualifiers(pointer[1])) is not None
            ):
                suffixes[identity] = qualifiers.suffix
            if (
                signature := nested_callable_signature(
                    node,
                    include_plain=include_plain,
                    expected_pointer_kind=pointer_kind,
                )
            ) is not None:
                signatures[identity] = signature
        seen.add(identity)
    return evidence


def decode_callable_alias_suffixes(payload: Any) -> dict[str, str] | None:
    if isinstance(payload, dict) and all(
        isinstance(key, str) and isinstance(value, str) and value in _SUFFIXES
        for key, value in payload.items()
    ):
        return payload
    return None


def decode_callable_alias_evidence(
    payload: dict[str, Any],
) -> CallableAliasEvidence | None:
    suffixes = decode_callable_alias_suffixes(payload.get("callable_alias_suffixes"))
    signatures = payload.get("nested_callable_alias_signatures")
    if (
        suffixes is None
        or not isinstance(signatures, dict)
        or not all(
            isinstance(key, str) and isinstance(value, str) and value
            for key, value in signatures.items()
        )
    ):
        return None
    return CallableAliasEvidence(
        callable_alias_suffixes=suffixes, nested_callable_alias_signatures=signatures
    )
