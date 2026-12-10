# SPDX-License-Identifier: Apache-2.0
"""Fold CastXML-only written body and direct include observations."""

from __future__ import annotations

from typing import Any

from ..model.graph_facts import (
    CONF_HIGH,
    GraphEdge,
    GraphNode,
    _decl_node_id,
    register_fact,
)
from ..model.graph_identity import header_node_id
from ..model.source_graph import SourceGraphSummary, _source_node_id
from .source_extractors.castxml_evidence import GRAPH_PRODUCER


def _file_node(graph: SourceGraphSummary, path: str) -> str:
    for candidate in (header_node_id(path), _source_node_id(path)):
        if graph.has_node(candidate):
            return candidate
    node_id = f"file://{path}"
    graph.add_node(
        GraphNode(id=node_id, kind="file", label=path, provenance=GRAPH_PRODUCER)
    )
    return node_id


def _module_node(graph: SourceGraphSummary, name: str, kind: str = "") -> str:
    node_id = f"cxx-module://{name}"
    graph.add_node(
        GraphNode(
            id=node_id,
            kind="cxx_module",
            label=name,
            provenance=GRAPH_PRODUCER,
            attrs={"module_unit_kind": kind} if kind else {},
        )
    )
    return node_id


def fold_native_observation(
    graph: SourceGraphSummary,
    node_by_id: dict[str, GraphNode],
    kind: str,
    source: str,
    target: str,
    row: dict[str, Any],
) -> int:
    raw = row.get("attrs")
    attrs = raw if isinstance(raw, dict) else {}
    if kind in {
        "FILE_INCLUDES_FILE",
        "CXX_MODULE_IMPORT",
        "COMPILE_UNIT_DEFINES_MODULE",
    }:
        if kind == "FILE_INCLUDES_FILE":
            src, dst = _file_node(graph, source), _file_node(graph, target)
        elif kind == "COMPILE_UNIT_DEFINES_MODULE":
            if not graph.has_node(source):
                return 0
            src, dst = source, _module_node(graph, target)
        else:
            src = (
                source
                if graph.has_node(source)
                else _module_node(graph, source, str(attrs.get("unit_kind", "")))
            )
            dst = (
                _file_node(graph, target)
                if attrs.get("import_kind") == "header-unit"
                else _module_node(graph, target)
            )
        edge = GraphEdge(
            src=src,
            dst=dst,
            kind=kind,
            provenance=GRAPH_PRODUCER,
            confidence=CONF_HIGH,
            attrs=attrs,
        )
        before = len(graph.edges)
        graph.add_edge(edge)
        return len(graph.edges) - before

    node_id = _decl_node_id(source)
    if attrs:
        node = node_by_id.get(node_id)
        if node is None:
            node = GraphNode(
                id=node_id,
                kind="source_decl",
                label=source,
                provenance=GRAPH_PRODUCER,
                confidence=CONF_HIGH,
            )
            graph.add_node(node)
            node_by_id[node_id] = node
        register_fact(node, GRAPH_PRODUCER, CONF_HIGH, {"written_body": attrs})
    return 0
