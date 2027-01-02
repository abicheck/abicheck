# SPDX-License-Identifier: Apache-2.0
"""Which part of a clang AST the type-edge walk reads."""

from __future__ import annotations

from typing import Any

from ..extract.headers.clang.tree_index import TreePaths, shared_tree_index
from .type_graph_index import (
    _FUNCTION_DECL_KINDS,
    _OTHER_TYPE_DECL_KINDS,
    _RECORD_DECL_KINDS,
)
from .type_graph_template_params import _PARAMETRIZED_DECL_KINDS

#: The nodes an edge comes from, or that decide where one belongs.
_EDGE_KINDS = (
    _RECORD_DECL_KINDS
    | _OTHER_TYPE_DECL_KINDS
    | _PARAMETRIZED_DECL_KINDS
    | _FUNCTION_DECL_KINDS
    | {"VarDecl", "FieldDecl", "CallExpr", "DeclRefExpr"}
)


def type_edge_paths(ast: dict[str, Any]) -> TreePaths:
    """The part of *ast* that :func:`_walk_types` reads."""
    return shared_tree_index(ast).paths(_EDGE_KINDS)


def _skipped_sibling(paths: TreePaths, last: int, position: int) -> bool:
    """Whether a declaration off every path stands between two siblings."""
    parents = paths.parents
    return last >= 0 and any(
        parents[between] == parents[position] for between in range(last + 1, position)
    )
