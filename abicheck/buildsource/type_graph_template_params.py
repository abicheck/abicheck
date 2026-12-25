# SPDX-License-Identifier: Apache-2.0
"""A template's own parameters are names inside it, not types it depends on.

``template <class T> struct Box { T v; };`` spells the field's type ``T``. No
declaration has that name, and renaming the parameter changes nothing a caller
can see, so an edge to a type node ``T`` would only make ``T -> U`` read as a
renamed type.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .type_graph_index import _TEMPLATE_DECL_KINDS, _TEMPLATE_PARM_DECL_KINDS

if TYPE_CHECKING:
    from .type_graph import TypeEdge

__all__ = ["without_parameters"]

#: Declarations that carry template parameters as their direct children.
_PARAMETRIZED_DECL_KINDS = _TEMPLATE_DECL_KINDS | {
    "ClassTemplatePartialSpecializationDecl",
    "VarTemplatePartialSpecializationDecl",
}


def without_parameters(node: dict[str, Any], edges: list[TypeEdge]) -> list[TypeEdge]:
    """*edges* found inside *node*, less those to one of its parameters or to a
    member of one (``typename T::value_type``)."""
    names = {
        str(child["name"])
        for child in node.get("inner") or ()
        if isinstance(child, dict)
        and child.get("kind") in _TEMPLATE_PARM_DECL_KINDS
        and child.get("name")
    }
    if not names:
        return edges
    return [
        edge
        for edge in edges
        if edge.dst.removeprefix("typename ").partition("::")[0] not in names
    ]
