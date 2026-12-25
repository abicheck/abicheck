# SPDX-License-Identifier: Apache-2.0
"""A function's parameter list as a source-name row spells it."""

from __future__ import annotations

from typing import Any

from .ast_inner import ast_inner
from .attributes import _function_qualifiers
from .template_default_entries import positional_spelling
from .written_types import resolved_text

__all__ = ["parameter_list"]


def parameter_list(
    node: dict[str, Any], levels: tuple[tuple[str, ...], ...]
) -> tuple[list[str], str]:
    """A function's parameter types, and its list as a row spells it, with the
    member qualifiers: ``(int, char) const``."""
    parameters = [
        positional_spelling(resolved_text(c.get("type") or {}), levels)
        for c in ast_inner(node)
        if isinstance(c, dict) and c.get("kind") == "ParmVarDecl"
    ]
    qualifiers = _function_qualifiers(
        str((node.get("type") or {}).get("qualType") or "")
    )
    suffix = "".join(
        f" {word}"
        for word in qualifiers.replace("&&", " && ").split()
        if word in {"const", "volatile", "&", "&&"}
    )
    return parameters, f"({', '.join(parameters)}){suffix}"
