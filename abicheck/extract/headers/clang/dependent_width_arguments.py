# SPDX-License-Identifier: Apache-2.0
"""Direct scalar widths of dependent C++ array and extended vector types."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from .ast_inner import ast_inner

_IDENTIFIER = r"([A-Za-z_]\w*)"
_VECTOR_ATTRIBUTE = re.compile(
    rf"{_IDENTIFIER}\s+__attribute__\s*\(\(\s*ext_vector_type\s*\(\s*{_IDENTIFIER}\s*\)\s*\)\s*\)",
    re.ASCII,
)
_VECTOR_ALIAS = re.compile(
    rf"(?:::)?[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*\s*<\s*{_IDENTIFIER}\s*,\s*{_IDENTIFIER}\s*>",
    re.ASCII,
)


def dependent_vector_argument(
    node: dict[str, Any],
    written: str,
    types: dict[str, tuple[int, int]],
    names: dict[str, str],
    bindings: dict[str, tuple[str, int, int]],
    canonical_slot: Callable[[str], tuple[str, int, int] | None],
) -> tuple[str, str] | None:
    source = _VECTOR_ATTRIBUTE.fullmatch(written) or _VECTOR_ALIAS.fullmatch(written)
    children = ast_inner(node)
    if (
        source is None
        or len(children) != 2
        or any(not isinstance(c, dict) for c in children)
    ):
        return None
    element, size = children
    element_slot = types.get(source[1])
    if (
        element_slot is None
        or element.get("kind") != "TemplateTypeParmType"
        or (element.get("depth"), element.get("index")) != element_slot
        or size.get("kind") != "DeclRefExpr"
    ):
        return None
    key = names.get(source[2])
    ref = size.get("referencedDecl") or {}
    ref_id = ref.get("id")
    if (
        key is None
        or ref.get("kind") != "NonTypeTemplateParmDecl"
        or not isinstance(ref_id, str)
    ):
        return None
    binding = bindings[key]
    if binding[0] != "int" or (size.get("type") or {}).get("qualType") != "int":
        return None
    # A uniqued vector type may retain the parameter from the alias or from
    # an earlier extension. Both the source and the AST slot must agree.
    if ref_id != key and (ref_id in bindings or canonical_slot(ref_id) != binding):
        return None
    _, depth, ordinal = binding
    left, right = element_slot
    return (
        f"type-parameter-{left}-{right} "
        f"__attribute__((ext_vector_type(non-type-parameter-{depth}-{ordinal})))",
        key,
    )


def dependent_array_argument(
    argument: dict[str, Any], node: dict[str, Any]
) -> tuple[str, dict[str, Any]] | None:
    """Recognize a simple array whose bound is a direct parameter reference."""
    if node.get("kind") == "QualType":
        qualified = ast_inner(node)
        if len(qualified) != 1 or not isinstance(qualified[0], dict):
            return None
        node = qualified[0]
    if node.get("kind") != "DependentSizedArrayType":
        return None
    children = ast_inner(node)
    if len(children) != 2 or any(not isinstance(c, dict) for c in children):
        return None
    element_type, ref = children
    if element_type.get("kind") not in ("BuiltinType", "TemplateTypeParmType"):
        return None
    bound = (ref.get("referencedDecl") or {}).get("name")
    spelled = (argument.get("type") or {}).get("qualType")
    suffix = f"[{bound}]"
    if not bound or not isinstance(spelled, str) or not spelled.endswith(suffix):
        return None
    return spelled.removesuffix(suffix), ref
