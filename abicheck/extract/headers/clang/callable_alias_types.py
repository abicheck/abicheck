# SPDX-License-Identifier: Apache-2.0
"""Clang's resolved type for an alias to a direct callable pointer."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from ....model.declarator_qualifiers import canonicalize_literal_exception_suffix
from .ast_inner import ast_inner

_ALIAS_KINDS = {"TypedefDecl", "TypeAliasDecl"}
_SCOPES = {"NamespaceDecl", "CXXRecordDecl"}
_LINKAGE = {"LinkageSpecDecl", "ExternCContextDecl"}
_DECLARATOR_WRAPPERS = frozenset({"QualType", "ParenType"})
_TYPE_WRAPPERS = _DECLARATOR_WRAPPERS | {"ElaboratedType", "TypedefType"}
_POINTER_ARITY = {"PointerType": 1, "MemberPointerType": 2}


def _unwrapped(
    node: dict[str, Any], wrappers: frozenset[str] = _TYPE_WRAPPERS
) -> dict[str, Any]:
    """Follow only wrappers of the current declarator."""
    while node.get("kind") in wrappers:
        children = ast_inner(node)
        if len(children) != 1:
            return {}
        node = children[0]
    return node


def callable_pointer_prototype(
    alias: dict[str, Any],
) -> tuple[str, dict[str, Any]] | None:
    roots = ast_inner(alias)
    if len(roots) != 1:
        return None
    pointer = _unwrapped(roots[0])
    kind = pointer.get("kind")
    slots = ast_inner(pointer)
    if kind not in _POINTER_ARITY or len(slots) != _POINTER_ARITY[kind]:
        return None
    # A member pointer's first type is its owner. The last is its pointee.
    prototype = _unwrapped(slots[-1], _DECLARATOR_WRAPPERS)
    return (kind, prototype) if prototype.get("kind") == "FunctionProtoType" else None


def literal_callable_suffix(proto: dict[str, Any]) -> str | None:
    """The ref/exception suffix, or unknown for an unsupported specification."""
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


def named_aliases(
    node: dict[str, Any], scope: tuple[str, ...] = ()
) -> Iterator[tuple[tuple[str, ...], dict[str, Any]]]:
    for child in ast_inner(node):
        kind = child.get("kind")
        name = child.get("name")
        if not isinstance(name, str):
            name = ""
        if kind in _ALIAS_KINDS and name and not child.get("isImplicit"):
            yield (*scope, name), child
        elif kind in _SCOPES and name and not child.get("isImplicit"):
            yield from named_aliases(child, (*scope, name))
        elif kind in _LINKAGE:
            yield from named_aliases(child, scope)


def resolved_callable_alias_targets(root: dict[str, Any]) -> dict[str, str]:
    """Qualified alias name to its compiler-resolved direct callable type."""
    seen: set[str] = set()
    targets: dict[str, str] = {}
    for scope, alias in named_aliases(root):
        name = "::".join(scope)
        if name in seen:
            targets.pop(name, None)
        elif (
            pointer := callable_pointer_prototype(alias)
        ) is not None and literal_callable_suffix(pointer[1]) is not None:
            fields = alias.get("type") or {}
            target = fields.get("desugaredQualType")
            immediate = _unwrapped(ast_inner(alias)[0], _DECLARATOR_WRAPPERS)
            if not target and immediate.get("kind") in _POINTER_ARITY:
                target = fields.get("qualType")
            if isinstance(target, str) and target:
                targets[name] = target
        seen.add(name)
    return targets
