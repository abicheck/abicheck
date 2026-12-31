# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""The dependency functions a header parse left out, as the header graph sees them."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from ..model.graph_facts import CONF_HIGH, GraphEdge, GraphNode, _decl_node_id
from ..model.vocabulary import ScopeOrigin
from .header_graph_ast_projection import _PROVENANCE

if TYPE_CHECKING:
    from ..model.snapshot import AbiSnapshot
    from ..model.source_graph import SourceGraphSummary
    from .header_graph_ast_projection import HeaderGraphAstProjection

__all__ = ["seed_skipped_functions"]


def _edge_endpoints(projection: HeaderGraphAstProjection) -> set[str]:
    """Every declaration an edge of *projection* starts or ends at."""
    named: set[str] = set()
    for t in projection.type_edges:
        named.update((t.src, t.dst))
    for c in projection.call_edges:
        named.update((c.caller, c.callee))
    if (facts := projection.semantic_facts) is not None:
        for o in facts.overrides[0]:
            named.update((o.src, o.dst))
        for r in facts.callbacks:
            named.update((r.src, r.dst))
        for instance in facts.templates:
            named.update(a.target_qname for a in instance.args if a.target_qname)
    return named


def seed_skipped_functions(
    graph: SourceGraphSummary,
    snapshot: AbiSnapshot,
    projection: HeaderGraphAstProjection | None,
    header_node: Callable[[str], str],
    classify: Callable[[str], ScopeOrigin],
) -> None:
    """Record the dependency functions the parse did not build, where one matters.

    Each of their headers keeps its node. A function keeps its own only when an
    edge names it: that edge's other end is then described by the function's
    name and header rather than by a bare linker name, which rename matching
    could not tell from a different function once a template argument moved.
    """
    skipped = snapshot.skipped_dependency_functions or {}
    named = _edge_endpoints(projection) if skipped and projection else frozenset()
    for header, functions in skipped.items():
        header_id = header_node(header)
        origin = classify(header)
        attrs = {"visibility": origin.value} if origin != ScopeOrigin.UNKNOWN else {}
        for symbol, name in functions.items():
            if symbol not in named:
                continue
            node_id = _decl_node_id(symbol)
            graph.add_node(
                GraphNode(
                    id=node_id,
                    kind="source_decl",
                    label=name,
                    provenance=_PROVENANCE,
                    confidence=CONF_HIGH,
                    attrs=dict(attrs),
                )
            )
            graph.add_edge(
                GraphEdge(
                    src=header_id,
                    dst=node_id,
                    kind="SOURCE_DECLARES",
                    provenance=_PROVENANCE,
                    confidence=CONF_HIGH,
                )
            )
