# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""A graph's id is hashed when it is first read, and describes the graph read."""

from __future__ import annotations

import copy

import pytest

from abicheck.model.source_graph import GraphEdge, GraphNode, SourceGraphSummary


def _graph(*names: str) -> SourceGraphSummary:
    graph = SourceGraphSummary()
    for name in names:
        graph.add_node(GraphNode(id=f"decl://{name}", kind="source_decl", label=name))
    for src, dst in zip(names, names[1:]):
        graph.add_edge(
            GraphEdge(src=f"decl://{src}", dst=f"decl://{dst}", kind="DECL_CALLS_DECL")
        )
    return graph


@pytest.fixture
def hashed(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls: list[int] = []
    real = SourceGraphSummary.compute_graph_id

    def counted(self: SourceGraphSummary) -> str:
        calls.append(len(self.nodes))
        return real(self)

    monkeypatch.setattr(SourceGraphSummary, "compute_graph_id", counted)
    return calls


def test_passes_that_finalize_a_graph_hash_it_once(hashed: list[int]) -> None:
    graph = _graph("a", "b").finalize()
    graph.add_node(GraphNode(id="decl://c", kind="source_decl", label="c"))
    graph.finalize()
    assert hashed == []
    assert graph.graph_id == graph.graph_id
    assert hashed == [3]


def test_a_finalized_id_is_the_computed_one_however_it_travels() -> None:
    expected = _graph("a", "b", "c").compute_graph_id()
    assert expected.startswith("sha256:")
    assert _graph("a", "b").compute_graph_id() != expected
    graph = _graph("a", "b", "c").finalize()
    for copied in (copy.copy(graph), copy.deepcopy(graph)):
        assert copied.graph_id == expected
        assert copied.to_dict()["graph_id"] == expected
    assert SourceGraphSummary.from_dict(graph.to_dict()).graph_id == expected


def test_a_change_between_finalize_and_the_first_read_is_in_the_id() -> None:
    graph = _graph("a", "b").finalize()
    graph.add_node(GraphNode(id="decl://c", kind="source_decl", label="c"))
    first = graph.graph_id
    assert first == graph.compute_graph_id()
    graph.add_node(GraphNode(id="decl://d", kind="source_decl", label="d"))
    assert graph.graph_id == first != graph.finalize().graph_id


def test_an_id_is_absent_before_finalize_and_kept_when_assigned() -> None:
    assert SourceGraphSummary().graph_id == SourceGraphSummary.graph_id == ""
    graph = SourceGraphSummary(graph_id="sha256:given")
    assert graph.graph_id == graph.to_dict()["graph_id"] == "sha256:given"
    assert graph.finalize().graph_id == graph.compute_graph_id() != "sha256:given"
