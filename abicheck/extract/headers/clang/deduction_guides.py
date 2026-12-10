# SPDX-License-Identifier: Apache-2.0
"""Read public, user-declared deduction guide signatures from a Clang AST."""

from __future__ import annotations

from typing import Any

from ....model.identity import canonicalize_type_param_references
from ....model.vocabulary import ScopeOrigin
from ...declaration_provenance import classify_origin
from ..std_reexports import _loc_file
from .ast_inner import ast_inner
from .constraints import FunctionConstraintIndex
from .explicit_specifier import explicit_specifier_fact

_TEMPLATE_PARAMETERS = {
    "TemplateTypeParmDecl",
    "NonTypeTemplateParmDecl",
    "TemplateTemplateParmDecl",
}
_SCOPES = {"NamespaceDecl", "CXXRecordDecl", "ClassTemplateDecl"}


def deduction_guide_entries(root: dict[str, Any]) -> list[tuple[str, str, str]]:
    entries: list[tuple[str, str, str]] = []
    file = ""
    constraint_index: FunctionConstraintIndex | None = None
    source_cache: dict[str, bytes | None] = {}

    def walk(
        node: dict[str, Any], scope: tuple[str, ...], parameters: tuple[str, ...]
    ) -> None:
        nonlocal file, constraint_index
        file = _loc_file(node, file)
        kind = node.get("kind")
        name = node.get("name")
        children = ast_inner(node)
        if kind in _SCOPES:
            part = str(name or "(anonymous)")
            if kind != "CXXRecordDecl" or scope[-1:] != (part,):
                scope = (*scope, part)

        if kind == "FunctionTemplateDecl":
            parameters = tuple(
                str(child.get("name") or "")
                for child in children
                if child.get("kind") in _TEMPLATE_PARAMETERS
            )
        if (
            kind == "CXXDeductionGuideDecl"
            and not node.get("isImplicit")
            and not any(child.get("kind") == "TemplateArgument" for child in children)
            and "(anonymous)" not in scope
            and isinstance(name, str)
        ):
            target = name.removeprefix("<deduction guide for ").removesuffix(">")
            type_ = node.get("type") or {}
            spelling = type_.get("desugaredQualType") or type_.get("qualType")
            if isinstance(spelling, str) and target != name and file:
                subject = "::".join((*scope, target))
                signature = canonicalize_type_param_references(spelling, parameters)
                if (
                    explicit_specifier_fact(
                        node, file_cache=source_cache, default_file=file
                    ).value
                    is True
                ):
                    signature += "\n  explicit"
                if parameters:
                    if constraint_index is None:
                        constraint_index = FunctionConstraintIndex(
                            root, declaration_kinds=frozenset({"CXXDeductionGuideDecl"})
                        )
                    constraints = constraint_index.signature(node, parameters)
                    if constraints:
                        signature += "\n  constrained " + ", ".join(constraints)
                entries.append((f"{subject}: {signature}", subject, file))
        for child in children:
            walk(child, scope, parameters)

    walk(root, (), ())
    return entries


def public_deduction_guides(
    entries: list[tuple[str, str, str]] | None,
    headers: list[tuple[str, ...]],
    dirs: list[tuple[str, ...]],
    have_public_set: bool,
) -> dict[str, str] | None:
    if entries is None or not have_public_set:
        return None
    return {
        signature: subject
        for signature, subject, file in entries
        if classify_origin(file, headers, dirs, have_public_set=True)
        == ScopeOrigin.PUBLIC_HEADER
    }
