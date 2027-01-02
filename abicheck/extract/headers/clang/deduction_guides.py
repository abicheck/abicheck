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
from .tree_index import TreeIndex, shared_tree_index

_TEMPLATE_PARAMETERS = {
    "TemplateTypeParmDecl",
    "NonTypeTemplateParmDecl",
    "TemplateTemplateParmDecl",
}
_GUIDE = "CXXDeductionGuideDecl"
_SCOPES = {"NamespaceDecl", "CXXRecordDecl", "ClassTemplateDecl"}


def deduction_guide_entries(root: dict[str, Any]) -> list[tuple[str, str, str]]:
    entries: list[tuple[str, str, str]] = []
    constraint_index: FunctionConstraintIndex | None = None
    source_cache: dict[str, bytes | None] = {}
    tree = shared_tree_index(root)
    for position in tree.positions({_GUIDE}):
        node = tree.nodes[position]
        name = node.get("name")
        if (
            node.get("isImplicit")
            or not isinstance(name, str)
            or any(
                child.get("kind") == "TemplateArgument"
                for child in ast_inner(node)
                if isinstance(child, dict)
            )
        ):
            continue
        scope, parameters = _enclosing(tree, position)
        target = name.removeprefix("<deduction guide for ").removesuffix(">")
        type_ = node.get("type") or {}
        spelling = type_.get("desugaredQualType") or type_.get("qualType")
        file = tree.file_at(position, _loc_file)
        if (
            "(anonymous)" in scope
            or not isinstance(spelling, str)
            or target == name
            or not file
        ):
            continue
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
                    root, declaration_kinds=frozenset({_GUIDE})
                )
            constraints = constraint_index.signature(node, parameters)
            if constraints:
                signature += "\n  constrained " + ", ".join(constraints)
        entries.append((f"{subject}: {signature}", subject, file))
    return entries


def _enclosing(
    tree: TreeIndex, position: int
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The scope of the node at *position*, and the parameters of the function
    template it is the pattern of."""
    scope: tuple[str, ...] = ()
    parameters: tuple[str, ...] = ()
    for node in tree.ancestors(position):
        kind = node.get("kind")
        if kind in _SCOPES:
            part = str(node.get("name") or "(anonymous)")
            if kind != "CXXRecordDecl" or scope[-1:] != (part,):
                scope = (*scope, part)
        elif kind == "FunctionTemplateDecl":
            parameters = tuple(
                str(child.get("name") or "")
                for child in ast_inner(node)
                if isinstance(child, dict) and child.get("kind") in _TEMPLATE_PARAMETERS
            )
    return scope, parameters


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
