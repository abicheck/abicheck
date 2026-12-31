# SPDX-License-Identifier: Apache-2.0
"""Namespace-scope record using declarations backed by Clang target IDs."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..std_reexports import _loc_file
from .ast_inner import ast_inner
from .skipped_subtree import file_after_children

_RECORDS = frozenset({"ClassTemplateDecl", "CXXRecordDecl", "RecordDecl"})
_TRANSPARENT = frozenset(
    {"TranslationUnitDecl", "LinkageSpecDecl", "ExportDecl", "NamespaceDecl"}
)


def record_reexports(
    root: dict[str, Any], is_public_header: Callable[[str], bool]
) -> dict[str, str]:
    """Map public namespace using names to the exact records or primary templates.

    Resolve the compiler's target ID after the walk. An embedded target name,
    without a matching declaration, does not establish which namespace owns it.
    """
    declarations: dict[str, str] = {}
    imports: list[tuple[str, str]] = []

    def walk(node: dict[str, Any], scope: tuple[str, ...] | None, file: str) -> str:
        file = _loc_file(node, file)
        kind, name = node.get("kind"), node.get("name")
        if scope is not None and kind in _RECORDS and isinstance(name, str):
            decl_id = node.get("id")
            if isinstance(decl_id, str) and not node.get("isImplicit"):
                declarations[decl_id] = "::".join((*scope, name))
        if (
            scope is not None
            and kind == "UsingShadowDecl"
            and isinstance(target := node.get("target"), dict)
        ):
            decl_id, leaf = target.get("id"), target.get("name")
            if (
                target.get("kind") in _RECORDS
                and isinstance(decl_id, str)
                and isinstance(leaf, str)
                and file
                and is_public_header(file)
            ):
                imports.append(("::".join((*scope, leaf)), decl_id))

        if kind == "NamespaceDecl" and scope is not None:
            scope = (*scope, name) if isinstance(name, str) and name else None
        elif kind not in _TRANSPARENT:
            scope = None
        if scope is None:  # nothing below is recorded
            return file_after_children(node, file, _loc_file)
        for child in ast_inner(node):
            if isinstance(child, dict):
                file = walk(child, scope, file)
        return file

    walk(root, (), "")
    targets: dict[str, set[str]] = {}
    for alias, decl_id in imports:
        if (target := declarations.get(decl_id)) is not None and alias != target:
            targets.setdefault(alias, set()).add(target)
    return {
        alias: next(iter(names))
        for alias, names in sorted(targets.items())
        if len(names) == 1
    }
