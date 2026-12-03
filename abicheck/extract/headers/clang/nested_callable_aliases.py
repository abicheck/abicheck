# SPDX-License-Identifier: Apache-2.0
"""Render typed callable aliases with at most one level of nested pointers."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, NamedTuple

from .ast_inner import ast_inner
from .callable_alias_types import _POINTER_ARITY, _TYPE_WRAPPERS, named_aliases

_QUALIFIERS = ("const", "volatile")
_LEAVES = {"BuiltinType", "EnumType", "RecordType"}
_REFERENCES = {"LValueReferenceType": "&", "RValueReferenceType": "&&"}


class _Rendered(NamedTuple):
    spelling: str
    callable_depth: int


def _unwrap(node: dict[str, Any]) -> tuple[dict[str, Any], tuple[str, ...]]:
    qualifiers: set[str] = set()
    while node.get("kind") in _TYPE_WRAPPERS:
        children = ast_inner(node)
        if len(children) != 1:
            return {}, ()
        if node["kind"] == "QualType":
            value = node.get("qualifiers")
            if not isinstance(value, str) or set(value.split()).difference(_QUALIFIERS):
                return {}, ()
            qualifiers.update(value.split())
        node = children[0]
    return node, tuple(word for word in _QUALIFIERS if word in qualifiers)


def _leaf_spelling(node: dict[str, Any]) -> str | None:
    spelling = (node.get("type") or {}).get("qualType")
    if not isinstance(spelling, str) or not spelling:
        return None
    if node.get("kind") != "BuiltinType" and (
        not (node.get("decl") or {}).get("name") or "(" in spelling
    ):
        return None  # An anonymous or local type needs cross-snapshot identity.
    return spelling


def _prototype_suffix(proto: dict[str, Any]) -> str | None:
    ref = proto.get("refQualifier", "")
    spec = proto.get("exceptionSpec")
    if ref not in ("", "&", "&&") or spec not in (None, "noexcept"):
        return None
    if proto.get("cc") != "cdecl" or any(
        attribute in proto
        for attribute in ("restrict", "noreturn", "producesResult", "regParm")
    ):
        return None
    # Clang emits this Boolean for both evaluated exception states. A bare
    # noexcept carries the exception kind without a condition.
    value = proto.get("conditionEvaluatesTo", True)
    if spec == "noexcept" and not isinstance(value, bool):
        return None
    parts = [word for word in _QUALIFIERS if proto.get(word) is True]
    if ref:
        parts.append(ref)
    if spec == "noexcept" and value:
        parts.append("noexcept")
    return " " + " ".join(parts) if parts else ""


def _pointer_declarator(prefix: str, cv: tuple[str, ...], declarator: str) -> str:
    pointer = prefix + " ".join(cv)
    if cv and declarator:
        return f"{pointer} {declarator}"
    return pointer + declarator


def _render_object_type(
    node: dict[str, Any], cv: tuple[str, ...], declarator: str
) -> str | None:
    """Render a leaf with an optional data pointer and outer reference."""
    reference = _REFERENCES.get(node.get("kind", ""))
    if reference is not None:
        children = ast_inner(node)
        if cv or len(children) != 1:
            return None
        declarator = reference + declarator
        node, cv = _unwrap(children[0])
    if node.get("kind") == "PointerType":
        children = ast_inner(node)
        if len(children) != 1:
            return None
        declarator = _pointer_declarator("*", cv, declarator)
        node, cv = _unwrap(children[0])
    if node.get("kind") not in _LEAVES or (spelling := _leaf_spelling(node)) is None:
        return None
    return " ".join((*cv, spelling, declarator)).rstrip()


def _render_type(
    node: dict[str, Any], declarator: str, depth: int, *, parameter: bool = False
) -> _Rendered | None:
    node, cv = _unwrap(node)
    if parameter:
        # The top-level cv of a by-value parameter is erased in a function type.
        cv = ()
    kind = node.get("kind")
    if (spelling := _render_object_type(node, cv, declarator)) is not None:
        return _Rendered(spelling, 0)
    if depth and kind in _POINTER_ARITY:
        return _render_pointer(node, declarator, depth, cv)
    return None


def _render_pointer(
    node: dict[str, Any], declarator: str, depth: int, cv: tuple[str, ...]
) -> _Rendered | None:
    kind = node["kind"]
    slots = ast_inner(node)
    if len(slots) != _POINTER_ARITY[kind]:
        return None
    owner = ""
    if kind == "MemberPointerType":
        record, qualifiers = _unwrap(slots[0])
        owner_type = _leaf_spelling(record)
        if record.get("kind") != "RecordType" or qualifiers or owner_type is None:
            return None
        owner = f"{owner_type}::"
    proto, qualifiers = _unwrap(slots[-1])
    if proto.get("kind") != "FunctionProtoType" or qualifiers:
        return None
    suffix = _prototype_suffix(proto)
    types = ast_inner(proto)
    if suffix is None or not types:
        return None

    args: list[str] = []
    max_depth = 0
    for arg in types[1:]:
        rendered = _render_type(arg, "", depth - 1, parameter=True)
        if rendered is None:
            return None
        args.append(rendered.spelling)
        max_depth = max(max_depth, rendered.callable_depth)
    if proto.get("variadic") is True:
        args.append("...")
    pointer = _pointer_declarator(f"{owner}*", cv, declarator)
    declaration = f"({pointer})({', '.join(args)}){suffix}"
    result = _render_type(types[0], declaration, depth - 1)
    if result is None:
        return None
    return _Rendered(result.spelling, 1 + max(max_depth, result.callable_depth))


def nested_callable_signature(
    alias: dict[str, Any], *, include_plain: bool = False
) -> str | None:
    children = ast_inner(alias)
    if len(children) != 1:
        return None
    rendered = _render_type(children[0], "", 2)
    minimum_depth = 1 if include_plain else 2
    if rendered is not None and rendered.callable_depth >= minimum_depth:
        return rendered.spelling
    return None


def nested_callable_alias_signatures(
    aliases: Iterable[tuple[str, dict[str, Any]]],
    *,
    include_plain: bool,
) -> dict[str, str]:
    """Resolve a stable signature only when the alias binds uniquely."""
    seen: set[str] = set()
    signatures: dict[str, str] = {}
    for name, alias in aliases:
        if name in seen:
            signatures.pop(name, None)
        elif (
            signature := nested_callable_signature(alias, include_plain=include_plain)
        ) is not None:
            signatures[name] = signature
        seen.add(name)
    return signatures


def clang_nested_callable_alias_signatures(
    root: dict[str, Any], *, include_plain: bool
) -> dict[str, str]:
    return nested_callable_alias_signatures(
        (("::".join(scope), alias) for scope, alias in named_aliases(root)),
        include_plain=include_plain,
    )
