# SPDX-License-Identifier: Apache-2.0
"""The tag behind an alias, in a Clang AST (``TAG_SLOT`` of the slot types)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .ast_inner import ast_inner

__all__ = ["own_tag"]

_TAGGED = ("RecordType", "EnumType")


def own_tag(alias: dict[str, Any], by_id: Mapping[str, Any]) -> str | None:
    """``struct T`` of the ``typedef struct T T;`` *alias* is, ``struct`` when
    its type has no tag, and ``None`` when it names another type. *by_id* holds
    the declarations, each with its AST ``node``."""
    node = alias
    while node.get("kind") not in _TAGGED:
        written = [
            child
            for child in ast_inner(node)
            if isinstance(child, dict) and str(child.get("kind", "")).endswith("Type")
        ]
        if len(written) != 1 or written[0].get("kind") not in (
            "ElaboratedType",
            "QualType",
            *_TAGGED,
        ):
            return None
        node = written[0]
    declared = by_id.get(str((node.get("decl") or {}).get("id")))
    if declared is None:
        return None
    name = str(declared.node.get("name") or "")
    if name not in ("", alias.get("name")):
        return None
    word = "enum" if node["kind"] == "EnumType" else declared.node.get("tagUsed")
    return f"{word} {name}".rstrip() if word else None
