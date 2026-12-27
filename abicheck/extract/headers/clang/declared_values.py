# SPDX-License-Identifier: Apache-2.0
"""What a client compiles or evaluates from one declaration it includes.

Facts of single AST nodes behind the ``client-body``, ``constant-variable``
and ``template-evaluation`` rows of ``model/source_name_table``.
"""

from __future__ import annotations

from typing import Any

from .ast_inner import ast_inner
from .inline_semantics import has_body

__all__ = ["client_compiles", "constant_evaluation", "constant_value"]

#: The library owns the copy of a function with one of these.
_LIBRARY_COPY = frozenset({"GNUInlineAttr", "DLLImportAttr"})


def constant_evaluation(node: dict[str, Any]) -> str:
    """The written specifier: ``consteval``, ``constexpr`` or ``""``."""
    if node.get("immediate"):
        return "consteval"
    return "constexpr" if node.get("constexpr") else ""


def client_compiles(node: dict[str, Any], *, in_class: bool) -> bool:
    """Whether a program that includes this declaration emits its own copy."""
    inline = in_class or node.get("inline") or node.get("constexpr")
    defined = has_body(node) or node.get("explicitlyDefaulted") == "default"
    return bool(inline and defined) and not any(
        isinstance(child, dict) and child.get("kind") in _LIBRARY_COPY
        for child in ast_inner(node)
    )


def constant_value(node: dict[str, Any]) -> str | None:
    """How far a caller may use a variable in a constant expression, as the
    ``constant-variable`` row states it; ``None`` when not at all."""
    if "parentDeclContextId" in node:
        return None  # The definition of a member its class already declared.
    written = node.get("type") or {}
    spelled = str(written.get("desugaredQualType") or written.get("qualType") or "")
    if node.get("constexpr"):
        return "constexpr"
    if spelled.startswith("const ") or spelled.endswith("const"):
        return f"const {spelled.removeprefix('const ') if node.get('init') else ''}"
    return None
