# SPDX-License-Identifier: Apache-2.0
"""Resolve CastXML's undumped class-template return specializations."""

from __future__ import annotations

from typing import Any
from xml.etree.ElementTree import Element

from ....model.name_decoration.macho_underscore import strip_darwin_itanium_decoration
from ..clang.ast_inner import ast_inner
from ..clang.context import has_explicit_asm_label
from ..clang.return_type import return_type
from .context import CastxmlParserContext
from .type_resolution import qualified_type_name


def _unresolved_deduction(node: Element | None) -> bool:
    return (
        node is not None
        and node.tag == "Unimplemented"
        and node.get("type_class") == "DeducedTemplateSpecialization"
    )


def deduced_return_targets(root: Element) -> frozenset[str]:
    missing = {
        node.get("id", "")
        for node in root.iter("Unimplemented")
        if _unresolved_deduction(node)
    }
    return frozenset(
        name
        for function in root.iter("Function")
        if function.get("returns", "") in missing and (name := function.get("mangled"))
    )


def clang_deduced_returns(
    root: dict[str, Any], targets: frozenset[str], target_triple: str | None = None
) -> dict[str, str]:
    """Read the Clang return type for each exact free-function symbol."""
    if not targets:
        return {}
    spellings: dict[str, set[str]] = {}
    pending = [root]
    while pending:
        node = pending.pop()
        if node.get("kind") == "FunctionDecl":
            name = node.get("mangledName")
            if isinstance(name, str) and name not in targets:
                name = strip_darwin_itanium_decoration(
                    name,
                    name,
                    target_triple,
                    has_asm_label=has_explicit_asm_label(node),
                )
            if name in targets and not node.get("isImplicit"):
                qualtype = node.get("type") or {}
                spelling = return_type(
                    qualtype.get("desugaredQualType") or qualtype.get("qualType", "")
                )
                if spelling:
                    spellings.setdefault(name, set()).add(spelling)
            continue
        pending.extend(child for child in ast_inner(node) if isinstance(child, dict))
    return {
        name: next(iter(seen)) for name, seen in spellings.items() if len(seen) == 1
    }


def deduced_return_id(ctx: CastxmlParserContext, function: Element) -> str:
    """Reuse the CastXML record only when Clang names it unambiguously."""
    original = function.get("returns", "")
    if function.tag != "Function" or not _unresolved_deduction(ctx.resolve(original)):
        return original
    spelling = ctx.clang_semantics.deduced_returns.get(function.get("mangled", ""))
    if spelling is None:
        return original
    matches = [
        record.get("id", "")
        for record in ctx.record_els
        if record.get("incomplete") != "1"
        and (qualified_type_name(ctx, record) or record.get("name")) == spelling
    ]
    return matches[0] if len(matches) == 1 and matches[0] else original
