# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""A graph narrowed to some of its edges equals one built from those edges."""

from __future__ import annotations

import dataclasses
import random

import pytest

from abicheck.model.graph_facts import GraphEdge, GraphNode
from abicheck.model.source_graph import SourceGraphSummary


@pytest.mark.parametrize("seed", range(10))
def test_edge_subset_equals_a_rebuilt_graph(seed: int) -> None:
    rng = random.Random(seed)
    graph = SourceGraphSummary()
    for i in range(12):
        graph.add_node(GraphNode(id=f"n{i}", kind="source_decl", label=f"n{i}"))
    for _ in range(30):
        ends = rng.sample(range(12), 2)
        graph.add_edge(GraphEdge(f"n{ends[0]}", f"n{ends[1]}", rng.choice("AB")))
    kept = [e for e in graph.edges if rng.random() < 0.5]
    before = graph.to_dict()

    narrowed = graph.with_edge_subset(kept)

    assert narrowed.to_dict() == dataclasses.replace(graph, edges=kept).to_dict()
    # The copy can grow without the original changing.
    narrowed.add_node(GraphNode(id="new", kind="source_decl", label="new"))
    dropped = [e for e in graph.edges if e not in kept]
    for edge in dropped:
        narrowed.add_edge(edge)
    assert len(narrowed.edges) == len(graph.edges)
    assert graph.to_dict() == before
