# SPDX-License-Identifier: Apache-2.0
"""A function's parameter list as a source-name row spells it."""

from __future__ import annotations

from typing import Any

from .ast_inner import ast_inner
from .attributes import _function_qualifiers
from .concept_constraints import _without_auto_constraints
from .qualifiers import function_cv_ref_qualifiers
from .template_default_entries import positional_spelling, with_invented_names
from .written_types import resolved_text

__all__ = ["parameter_list"]


def parameter_list(
    node: dict[str, Any], levels: tuple[tuple[str, ...], ...]
) -> tuple[list[str], str]:
    """The parameter types of a function, and its member qualifiers with a space
    before each: a row spells the list as ``(int, char) const``."""
    written = [
        _without_auto_constraints(resolved_text(c.get("type") or {}))
        for c in ast_inner(node)
        if isinstance(c, dict) and c.get("kind") == "ParmVarDecl"
    ]
    named = with_invented_names(written, levels[0]) if levels else written
    parameters = [positional_spelling(text, levels) for text in named]
    is_const, is_volatile, reference = function_cv_ref_qualifiers(
        _function_qualifiers(str((node.get("type") or {}).get("qualType") or ""))
    )
    words = ("const" * is_const, "volatile" * is_volatile, reference)
    return parameters, "".join(f" {word}" for word in words if word)
