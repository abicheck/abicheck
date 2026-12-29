# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""Rename reconciliation compares nodes by id, not each node with every other.

A node equality check compares every attribute, and ICU's versioned inline
namespace leaves tens of thousands of nodes unmatched on each side at once: the
comparison did not finish. The oracle for the results is a brute-force
restatement of the documented rules; the one for the cost is the input size.
"""

from __future__ import annotations

import random

import pytest

from abicheck.buildsource.graph_reconcile import reconcile_added_removed
from abicheck.buildsource.source_graph import GraphEdge, GraphNode, SourceGraphSummary


def _graph(
    side: str, contexts: list[int]
) -> tuple[SourceGraphSummary, list[GraphNode]]:
    """One function per entry of *contexts*, declared by that numbered header."""
    graph = SourceGraphSummary()
    nodes = []
    for number in sorted(set(contexts)):
        path = f"include/h{number}.h"
        graph.add_node(GraphNode(id=f"header://{path}", kind="header", label=path))
    for i, number in enumerate(contexts):
        name = f"{side}::f{i}"
        node = GraphNode(
            id=f"decl://{side}/{i}",
            kind="source_decl",
            label=name,
            attrs={"qualified_name": name},
        )
        graph.add_node(node)
        nodes.append(node)
        graph.add_edge(
            GraphEdge(f"header://include/h{number}.h", node.id, "SOURCE_DECLARES")
        )
    return graph.finalize(), nodes


@pytest.mark.parametrize("seed", range(12))
def test_a_position_pairs_only_when_one_node_holds_it_on_each_side(seed: int) -> None:
    rng = random.Random(seed)
    old_at = [rng.randrange(8) for _ in range(rng.randrange(1, 12))]
    new_at = [rng.randrange(8) for _ in range(rng.randrange(1, 12))]
    old_graph, removed = _graph("v1", old_at)
    new_graph, added = _graph("v2", new_at)

    result = reconcile_added_removed(removed, added, old_graph, new_graph)

    paired = {(p.old_node.id, p.new_node.id) for p in result.reconciled}
    assert paired == {
        (f"decl://v1/{old_at.index(h)}", f"decl://v2/{new_at.index(h)}")
        for h in range(8)
        if old_at.count(h) == 1 and new_at.count(h) == 1
    }
    assert {n.id for n in result.ambiguous_old} == {
        f"decl://v1/{i}"
        for i, h in enumerate(old_at)
        if new_at.count(h) > 1 or (new_at.count(h) == 1 and old_at.count(h) > 1)
    }
    assert {n.id for n in result.true_removed} == {
        f"decl://v1/{i}" for i, h in enumerate(old_at) if h not in new_at
    }
    assert {n.id for n in result.ambiguous_new} == {
        f"decl://v2/{i}" for i, h in enumerate(new_at) if new_at.count(h) > 1
    }


@pytest.mark.parametrize("headers", [1, 40], ids=["one-header", "many-headers"])
def test_unmatched_nodes_are_not_compared_with_each_other(
    monkeypatch: pytest.MonkeyPatch, headers: int
) -> None:
    compared = 0
    real = GraphNode.__eq__

    def counting(self: GraphNode, other: object) -> bool:
        nonlocal compared
        compared += 1
        return real(self, other)

    size = 400
    old_graph, removed = _graph("v1", [i % headers for i in range(size)])
    new_graph, added = _graph("v2", [i % headers for i in range(size)])
    monkeypatch.setattr(GraphNode, "__eq__", counting)
    result = reconcile_added_removed(removed, added, old_graph, new_graph)
    assert len(result.ambiguous_old) == len(result.ambiguous_new) == size
    assert compared <= 2 * size
