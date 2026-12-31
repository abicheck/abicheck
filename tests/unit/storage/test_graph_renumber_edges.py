# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Edge branches of the graph closure renumbering and of merging package
carriers with an export's own blocked sections (ADR-062 D14/D18).

Each case names the input shape that takes the branch and asserts the
observable result against a value written out here, not one computed by the
code under test."""

from __future__ import annotations

import pytest

from abicheck.errors import SnapshotError
from abicheck.model import AbiSnapshot, Function
from abicheck.model.bundle_facts import BundleFacts
from abicheck.model.graph_facts import GraphEdge, GraphFact, GraphNode
from abicheck.model.source_graph import SourceGraphSummary
from abicheck.serialization import SCHEMA_VERSION, bundle_facts_to_dict
from abicheck.storage.closure_graph_renumber import renumber_graph
from abicheck.storage.closure_identity import graph_rewrite_factory
from abicheck.storage.import_bundle_facts import import_bundle_facts
from abicheck.storage.package import InMemoryObjectStore, ObjectRef
from abicheck.storage.wire_extensions import (
    CARRIERS_OBJECT_KIND,
    WIRE_EXTENSIONS_KEY,
    WireExtensions,
    attach_package_carriers,
)

_RAW = "(lambda at /src/inc/a.h:3:5)"
_STRIPPED = "(lambda:a.h:3:5)"


def _graph(*nodes: GraphNode, edges: tuple[GraphEdge, ...] = ()) -> SourceGraphSummary:
    return SourceGraphSummary(nodes=list(nodes), edges=list(edges))


def test_marker_free_graph_is_returned_unchanged() -> None:
    graph = _graph(GraphNode(id="decl://f", kind="source_decl", label="f"))
    assert renumber_graph(graph, graph_rewrite_factory({})) is graph
    assert renumber_graph(None, graph_rewrite_factory({})) is None


def test_marker_only_in_an_edge_fact_is_still_renumbered() -> None:
    a = GraphNode(id="decl://a", kind="source_decl", label="a")
    b = GraphNode(id="decl://b", kind="source_decl", label="b")
    edge = GraphEdge(src=a.id, dst=b.id, kind="decl_uses_type")
    # The winning fact hides the marker from the resolved attrs; only the
    # losing fact retains it.
    edge.facts = [
        GraphFact(producer="a", attrs={"t": "plain"}, confidence="high"),
        GraphFact(producer="b", attrs={"t": f"f<{_STRIPPED}>"}, confidence="low"),
    ]
    graph = _graph(a, b, edges=(edge,))
    assert "lambda" not in str(graph.edges[0].attrs)
    out = renumber_graph(graph, graph_rewrite_factory({}))
    assert out is not graph
    (renumbered,) = out.edges
    losing = next(f for f in renumbered.facts if f.producer == "b")
    assert losing.attrs["t"] == "f<(lambda:a.h#1)>"


def test_hint_without_a_closure_marker_needs_no_rewrite() -> None:
    # "(lambda" is a hint, but no stripped or raw closure coordinate follows.
    node = GraphNode(id="decl://g<(lambda)>", kind="source_decl", label="g")
    graph = _graph(node)
    assert renumber_graph(graph, graph_rewrite_factory({})) is graph


def test_raw_spelling_is_stripped_and_numbered() -> None:
    node = GraphNode(id=f"decl://f<{_RAW}>", kind="source_decl", label="f")
    out = renumber_graph(_graph(node), graph_rewrite_factory({}))
    assert [n.id for n in out.nodes] == ["decl://f<(lambda:a.h#1)>"]


class _Store:
    def __init__(self, raw: object) -> None:
        self.raw = raw

    def get(self, digest: str) -> object:
        return self.raw


def test_package_carriers_merge_with_the_exports_blocked_sections() -> None:
    blocked = WireExtensions(
        passthrough_sections={"layout": {"x": 1}},
        passthrough_versions={"layout": 9},
    )
    document = {WIRE_EXTENSIONS_KEY: blocked}
    stored = WireExtensions(passthrough_sections={"vendor": {"y": 2}})
    ref = ObjectRef(kind=CARRIERS_OBJECT_KIND, digest="sha256:" + "0" * 64)
    attach_package_carriers(document, _Store(stored.to_wire()), ref, "lib")
    merged = document[WIRE_EXTENSIONS_KEY]
    assert merged.passthrough_sections == {"vendor": {"y": 2}, "layout": {"x": 1}}
    assert merged.passthrough_versions["layout"] == 9


def test_a_carrier_reference_of_another_kind_is_refused() -> None:
    raw = WireExtensions(passthrough_sections={"vendor": {"y": 2}}).to_wire()
    document: dict = {}
    with pytest.raises(SnapshotError, match="carrier reference of kind 'section'"):
        attach_package_carriers(
            document,
            _Store(raw),
            ObjectRef(kind="section", digest="sha256:" + "0" * 64),
            "lib",
        )
    assert WIRE_EXTENSIONS_KEY not in document


def test_carriers_are_charged_before_they_are_decoded() -> None:
    raw = WireExtensions(passthrough_sections={"vendor": {"y": 2}}).to_wire()
    document: dict = {}
    seen: list[object] = []

    def refuse(carriers: object) -> None:
        seen.append(carriers)
        raise ValueError("over budget")

    ref = ObjectRef(kind=CARRIERS_OBJECT_KIND, digest="sha256:" + "0" * 64)
    with pytest.raises(ValueError, match="over budget"):
        attach_package_carriers(document, _Store(raw), ref, "lib", refuse)
    assert seen == [raw]
    assert WIRE_EXTENSIONS_KEY not in document


def test_carriers_for_a_name_that_is_no_member_are_refused() -> None:
    snap = AbiSnapshot(
        library="liba.so.1",
        version="1",
        functions=[Function(name="f", mangled="f", return_type="int")],
    )
    doc = bundle_facts_to_dict(BundleFacts(per_library_snapshots={"liba.so.1": snap}))
    store = InMemoryObjectStore()
    with pytest.raises(
        ValueError, match=r"carriers name no bundle member: \['libb.so.1'\]"
    ):
        import_bundle_facts(
            doc,
            store=store,
            max_known_schema_version=SCHEMA_VERSION,
            carriers={"libb.so.1": WireExtensions()},
        )
    # Refused before any member was written.
    assert store._objects == {}


def _reference_renumber(graph, make_rewrite):
    """The rewrite before it skipped marker-free strings: every string of
    the document goes to the factory and through the rewrite, and the
    result is compared whole."""

    def _rewrite(v, fn):
        if isinstance(v, str):
            return fn(v)
        if isinstance(v, dict):
            return {fn(k): _rewrite(x, fn) for k, x in v.items()}
        if isinstance(v, list | tuple):
            return [_rewrite(x, fn) for x in v]
        return v

    document = graph.to_dict()
    strings: list[str] = []

    def walk(v):
        if isinstance(v, str):
            strings.append(v)
        elif isinstance(v, dict):
            for k, x in v.items():
                strings.append(k)
                walk(x)
        elif isinstance(v, list | tuple):
            for x in v:
                walk(x)

    walk(document)
    rewrite = make_rewrite(strings)
    if rewrite is None:
        return graph
    rewritten = _rewrite(document, rewrite)
    if rewritten == document:
        return graph
    rewritten.pop("graph_id", None)
    rewritten.pop("indexes", None)
    return type(graph).from_dict(rewritten)


@pytest.mark.parametrize("seed", range(40))
def test_rewriting_only_marker_strings_matches_rewriting_every_string(seed) -> None:
    import random

    rng = random.Random(seed)
    spellings = [
        "plain",
        _RAW,
        _STRIPPED,
        "(lambda:b.h:9:1)",
        "(unnamed struct at /x/c.h:4:2)",
        "(anonymous namespace)",
        "f<(lambda:a.h:3:5), (lambda:a.h:7:1)>",
        # JSON escapes around and inside a marker-bearing string.
        'q\\"(lambda:a.h:3:5)\\"',
        "back\\\\(lambda:a.h:3:5)\\\\",
        'x\\\\"(unnamed struct at /x/c.h:4:2)',
        "unicode \u00e9 (lambda:a.h:3:5)\nline",
    ]
    nodes = [
        GraphNode(
            id=f"decl://n{i}<{rng.choice(spellings)}>",
            kind="source_decl",
            label=rng.choice(spellings),
            attrs={rng.choice(spellings): rng.choice(spellings)},
        )
        for i in range(rng.randint(1, 6))
    ]
    edges = tuple(
        GraphEdge(
            src=rng.choice(nodes).id,
            dst=rng.choice(nodes).id,
            kind="decl_uses_type",
            attrs={"t": rng.choice(spellings)},
        )
        for _ in range(rng.randint(0, 5))
    )
    flat = {("lambda", "a.h", 3, 5): 1} if rng.random() < 0.5 else {}
    graph = _graph(*nodes, edges=edges)
    got = renumber_graph(graph, graph_rewrite_factory(flat))
    want = _reference_renumber(graph, graph_rewrite_factory(flat))
    assert (got is graph) == (want is graph)
    assert got.to_dict() == want.to_dict()


def test_a_graph_whose_text_holds_no_marker_is_returned_as_is(monkeypatch) -> None:
    # The cheap pre-check can over-approximate (it reads ``str()`` of
    # attrs/facts); the JSON-text search is what decides.
    import abicheck.storage.closure_graph_renumber as cgr

    monkeypatch.setattr(cgr, "_entity_hinted", lambda entity: True)
    graph = _graph(GraphNode(id="decl://plain", kind="source_decl", label="p"))
    seen: list[list[str]] = []
    assert renumber_graph(graph, lambda s: seen.append(s)) is graph
    assert seen == []


def test_a_factory_with_nothing_to_rewrite_keeps_the_graph() -> None:
    node = GraphNode(id=f"decl://f<{_RAW}>", kind="source_decl", label="f")
    graph = _graph(node)
    seen: list[list[str]] = []

    def factory(strings: list[str]) -> None:
        seen.append(strings)

    assert renumber_graph(graph, factory) is graph
    assert seen == [[n.id for n in graph.nodes]]
    assert "(lambda" in seen[0][0]


@pytest.mark.parametrize("seed", range(40))
def test_entities_that_meet_after_renumbering_merge(seed: int) -> None:
    """A copied entity whose key is already taken, or is an alias of another
    one, is merged as a rebuild from the document merges it."""
    import random

    rng = random.Random(seed)
    numbered = "(lambda:a.h#1)"  # what `_STRIPPED` and `_RAW` become
    ids = [f"decl://f<{s}>" for s in (_RAW, _STRIPPED, numbered, "int", "long")]
    rng.shuffle(ids)
    nodes = [
        GraphNode(
            id=i, kind="source_decl", label=f"n{k}", provenance=f"p{k}", attrs={"k": k}
        )
        for k, i in enumerate(ids)
    ]
    edges = [
        GraphEdge(
            src=rng.choice(ids),
            dst=rng.choice(ids),
            kind="decl_uses_type",
            provenance=f"e{k}",
            attrs={"k": k},
        )
        for k in range(8)
    ]
    graph = SourceGraphSummary()
    if seed % 2:
        graph.add_identity_alias("decl://g", f"decl://f<{_STRIPPED}>")
    for node in nodes:
        graph.add_node(node)
    for edge in edges:
        graph.add_edge(edge)
    if seed % 4 > 1:
        # Written over since its facts were resolved.
        graph.nodes[0].attrs = {"k": "stale"}
        graph.edges[0].attrs = {"k": "stale"}
    before = graph.to_dict()

    got = renumber_graph(graph, graph_rewrite_factory({}))

    want = _reference_renumber(graph, graph_rewrite_factory({}))
    assert got.to_dict() == want.to_dict()
    assert len(got.nodes) < len(ids)
    assert len({n.id for n in got.nodes}) == len(got.nodes)
    assert graph.to_dict() == before
