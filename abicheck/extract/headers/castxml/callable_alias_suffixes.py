# SPDX-License-Identifier: Apache-2.0
"""Join direct callable pointer alias qualifiers by scoped declaration."""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

from ....model.declarator_qualifiers import canonicalize_literal_exception_suffix
from ..clang.ast_inner import ast_inner

if TYPE_CHECKING:
    from xml.etree.ElementTree import Element


_ALIAS_KINDS = {"TypedefDecl", "TypeAliasDecl"}
_CLANG_SCOPES = {"NamespaceDecl", "CXXRecordDecl"}
_XML_SCOPES = {"Namespace", "Class", "Struct", "Union"}
_XML_TARGET_KIND = {"FunctionType": "PointerType", "MethodType": "MemberPointerType"}
_LINKAGE = {"LinkageSpecDecl", "ExternCContextDecl"}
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
    pointer = index.get(el.get("type", ""))
    if pointer is not None and pointer.tag == "CvQualifiedType":
        pointer = index.get(pointer.get("type", ""))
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


def _unwrap(node: dict[str, Any]) -> dict[str, Any]:
    """Follow Clang's transparent pointer or pointee type wrappers."""
    while node.get("kind") in {"QualType", "ParenType"}:
        children = ast_inner(node)
        if len(children) != 1:
            return {}
        node = children[0]
    return node


def _literal_suffix(node: dict[str, Any], pointer_kind: str) -> str | None:
    children = ast_inner(node)
    if len(children) != 1:
        return None
    pointer = _unwrap(children[0])
    if pointer.get("kind") != pointer_kind:
        return None
    children = ast_inner(pointer)
    expected_arity = 1 if pointer_kind == "PointerType" else 2
    if len(children) != expected_arity:
        return None
    proto = _unwrap(children[-1])
    if proto.get("kind") != "FunctionProtoType" or proto.get("cc") != "cdecl":
        return None
    ref = proto.get("refQualifier", "")
    if ref not in ("", "&", "&&"):
        return None
    suffix = f" {ref}" if ref else ""
    spec = proto.get("exceptionSpec")
    if spec is None:
        return suffix
    if spec != "noexcept":
        return None
    spelling = (proto.get("type") or {}).get("qualType") or ""
    canonical = canonicalize_literal_exception_suffix(spelling)
    if canonical.endswith(" noexcept"):
        return suffix + " noexcept"
    if canonical != spelling:
        return suffix
    return None


def _clang_aliases(
    node: dict[str, Any], scope: tuple[str, ...] = ()
) -> Iterator[tuple[tuple[str, ...], dict[str, Any]]]:
    for child in ast_inner(node):
        kind = child.get("kind")
        name = child.get("name")
        if kind in _ALIAS_KINDS and name and not child.get("isImplicit"):
            yield (*scope, name), child
        elif kind in _CLANG_SCOPES and name and not child.get("isImplicit"):
            yield from _clang_aliases(child, (*scope, name))
        elif kind in _LINKAGE:
            yield from _clang_aliases(child, scope)


def resolve_callable_alias_suffixes(
    root: dict[str, Any], candidates: dict[tuple[str, ...], tuple[str, str]]
) -> dict[str, str]:
    if not candidates:
        return {}
    seen: set[str] = set()
    values: dict[str, str] = {}
    for key, node in _clang_aliases(root):
        candidate = candidates.get(key)
        if candidate is None:
            continue
        identity, pointer_kind = candidate
        if identity in seen:
            values.pop(identity, None)
        elif (suffix := _literal_suffix(node, pointer_kind)) is not None:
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
