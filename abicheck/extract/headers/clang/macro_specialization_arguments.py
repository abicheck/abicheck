# SPDX-License-Identifier: Apache-2.0
"""Read direct dependent template arguments at macro expansion sites."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .ast_inner import ast_inner

ScalarSlot = tuple[str, int, int]


def _direct_node(argument: dict[str, Any]) -> dict[str, Any] | None:
    current = argument
    while len(children := ast_inner(current)) == 1:
        child = children[0]
        if not isinstance(child, dict):
            return None
        if child.get("kind") != "ElaboratedType":
            return child
        current = child
    return None


def _scalar_value(
    node: dict[str, Any],
    bindings: dict[str, ScalarSlot],
    canonical_slot: Callable[[str], ScalarSlot | None],
) -> tuple[str, set[str]] | None:
    reference = node.get("referencedDecl") or {}
    key = reference.get("id")
    if reference.get("kind") != "NonTypeTemplateParmDecl" or not isinstance(key, str):
        return None
    slot = bindings.get(key)
    if slot is None:
        slot = canonical_slot(key)
        candidates = [name for name, parameter in bindings.items() if parameter == slot]
        if slot is None or len(candidates) != 1:
            return None
        (key,) = candidates
    spelling, depth, ordinal = slot
    info = node.get("type") or {}
    if (
        spelling == "auto"
        or spelling.endswith("...")
        or "<" in spelling
        or (info.get("desugaredQualType") or info.get("qualType")) != spelling
    ):
        return None
    return f"non-type-parameter-{depth}-{ordinal}", {key}


def _type_leaf(
    node: dict[str, Any], type_slots: set[tuple[int, int]]
) -> tuple[str, set[str]] | None:
    kind = node.get("kind")
    if kind == "TemplateTypeParmType":
        level, ordinal = node.get("depth"), node.get("index")
        if (
            type(level) is int
            and type(ordinal) is int
            and (level, ordinal) in type_slots
            and not node.get("containsUnexpandedPack")
        ):
            return f"type-parameter-{level}-{ordinal}", set()
    elif kind in ("BuiltinType", "EnumType", "RecordType"):
        info = node.get("type") or {}
        name = info.get("desugaredQualType") or info.get("qualType")
        if isinstance(name, str) and name:
            return name, set()
    return None


def macro_nested_argument(
    argument: dict[str, Any],
    bindings: dict[str, ScalarSlot],
    canonical_slot: Callable[[str], ScalarSlot | None],
    type_slots: set[tuple[int, int]],
    depth: int = 0,
) -> tuple[str, set[str]] | None:
    """Recover only direct binders proved by Clang's type and parameter IDs."""
    if (
        depth >= 16
        or argument.get("isPack")
        or (node := _direct_node(argument)) is None
    ):
        return None
    kind = node.get("kind")
    if kind == "DeclRefExpr":
        return _scalar_value(node, bindings, canonical_slot)
    if kind != "TemplateSpecializationType":
        return _type_leaf(node, type_slots)
    if node.get("isAlias"):
        return None
    template = node.get("templateName")
    children = ast_inner(node)
    if not isinstance(template, str) or not template or not children:
        return None
    parts = []
    used = set()
    for child in children:
        if (
            child.get("kind") != "TemplateArgument"
            or (
                part := macro_nested_argument(
                    child, bindings, canonical_slot, type_slots, depth + 1
                )
            )
            is None
        ):
            return None
        text, keys = part
        parts.append(text)
        used.update(keys)
    return f"{template.removeprefix('::')}<{', '.join(parts)}>", used
