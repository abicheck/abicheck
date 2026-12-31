# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Closure-marker renumbering of a snapshot's L5/surface graph.

`closure_identity.renumber_anonymous_closure_identities` rewrites every
closure marker's ``:<line>:<col>`` discriminator to a stable ``#N`` ordinal
across the flat identity fields. The graph (``AbiSnapshot.surface_graph``,
aliased by ``build_source.source_graph``) spells the same closures in its
node ids, labels, edge endpoints and attributes, so without this module a
closure read as ``Foo<(lambda:x.h#1)>`` in the flat snapshot and
``Foo<(lambda:x.h:20:5)>`` in its graph node.

**Numbering.** A closure the flat fields name gets the flat ordinal. A
closure only the graph names (an internal helper visible only in L5) is
numbered after every flat ordinal of its ``(marker, header)`` group, in
source position order -- the rule hybrid conflict-only markers already use
(`_extend_ordinals_with_conflict_only_markers`) -- so adding the graph never
moves a flat ordinal. A raw ``(lambda at <path>:...)`` spelling is stripped
first, as on the flat load path.

**Laziness (ADR-062 D18).** A stored graph is decoded on first access
(`model.lazy_graph.PendingGraph`). Its pending decoder is wrapped so the
renumbering runs when it decodes; nothing is decoded at load. The compact
table can prove that no rewrite is needed. Other inputs use the same
graph rewrite as the eager path.
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable, Iterator
from typing import Any

from ..model.lazy_graph import PendingGraph, pending_decoder, set_pending_graph
from .graph_table_codec import is_graph_table
from .surface_graph_codec import GraphPayloadDecoder

__all__ = ["renumber_graph", "renumber_snapshot_graphs"]

#: Given every string of a graph, the rewrite to apply to each, or ``None``
#: when nothing changes. Supplied by ``closure_identity`` (which owns the
#: ordinal rules), so this module imports nothing from it.
RewriteFactory = Callable[[list[str]], "Callable[[str], str] | None"]
#: Cheap substring test for any closure/anonymous marker spelling.
_MARKER_HINTS = ("(lambda", "(unnamed", "(anonymous")


#: Every marker spelling, as it appears inside a JSON string token. JSON's
#: structure has no parentheses, so a match always lies inside a string.
_MARKER_RE = re.compile(r"\((?:lambda|unnamed|anonymous)")


def _escaped(text: str, pos: int) -> bool:
    """Whether the ``"`` at *pos* is escaped (an odd backslash run before it)."""
    run = 0
    while pos - run > 0 and text[pos - run - 1] == "\\":
        run += 1
    return run % 2 == 1


def _marker_spans(text: str) -> list[tuple[int, int]]:
    """``(start, end)`` of every JSON string token in *text* that holds a
    marker hint, in document order, each once. A string without a hint is
    never rewritten (every marker pattern starts with one), so neither the
    rewrite factory nor the rewrite needs to see it."""
    spans: list[tuple[int, int]] = []
    last_end = -1
    for match in _MARKER_RE.finditer(text):
        pos = match.start()
        if pos < last_end:
            continue
        # No unescaped quote can sit between a token's opening quote and the
        # hint, so the nearest unescaped quote on each side bounds the token.
        start = text.rfind('"', 0, pos)
        while _escaped(text, start):
            start = text.rfind('"', 0, start)
        end = text.find('"', pos)
        while _escaped(text, end):
            end = text.find('"', end + 1)
        spans.append((start, end + 1))
        last_end = end + 1
    return spans


def _hinted(text: str) -> bool:
    # Every hint opens with "(": most strings have none and stop here.
    return "(" in text and any(h in text for h in _MARKER_HINTS)


def _entity_hinted(entity: Any) -> bool:
    """Whether a node or an edge can spell a marker. Its retained ``facts``
    are asked too: a fact can keep a spelling its resolved ``attrs`` no longer
    show."""
    ends = (
        (entity.id, entity.label) if hasattr(entity, "id") else (entity.src, entity.dst)
    )
    return (
        any(map(_hinted, ends))
        or _hinted(str(entity.attrs))
        or _hinted(str(getattr(entity, "facts", "")))
    )


class _Marked:
    """One JSON document that may spell markers, as text: the search and the
    splice run in C."""

    def __init__(self, document: Any) -> None:
        self.text = json.dumps(document, ensure_ascii=False)
        self.spans = _marker_spans(self.text)
        # Every token decoded in one parse, as the elements of a JSON array.
        tokens = ",".join(self.text[a:b] for a, b in self.spans)
        self.strings: list[str] = json.loads(f"[{tokens}]")

    def rewritten(self, changed: dict[str, str]) -> Any:
        """The document with *changed* applied; ``None`` when it holds none."""
        pieces: list[str] = []
        cursor = 0
        for (a, b), old in zip(self.spans, self.strings, strict=True):
            if old in changed:
                new = json.dumps(changed[old], ensure_ascii=False)
                pieces += (self.text[cursor:a], new)
                cursor = b
        if not pieces:
            return None
        return json.loads("".join([*pieces, self.text[cursor:]]))


def _own_copy(entity: Any) -> Any:
    """*entity* for another graph, which may merge a second registration into
    it: that rebinds its fields and appends to ``facts``."""
    kind = type(entity)
    clone = object.__new__(kind)
    for name in kind.__slots__:  # copy.copy's own protocol took 4x as long
        setattr(clone, name, getattr(entity, name))
    clone.facts = list(entity.facts)
    return clone


def _register_copy(graph: Any, entity: Any) -> None:
    """``add_node``/``add_edge`` for the copy of a registered entity.

    Its registration in the graph it comes from resolved its facts and
    normalized its ids, so all that is left is to index it. It goes the whole
    way when *graph* already has its key, spells it by an alias, or its
    attributes no longer are what its facts resolve to."""
    is_node = hasattr(entity, "id")
    settled = entity.facts and entity.attrs == entity.resolved
    if is_node:
        if settled and entity.id == graph.resolve_node_id(entity.id):
            if entity.id not in graph._node_ids:
                graph.nodes.append(entity)
                graph._node_ids.add(entity.id)
                graph._node_by_id[entity.id] = entity
                return
        graph.add_node(entity)
        return
    if (
        settled
        and entity.src == graph.resolve_node_id(entity.src)
        and entity.dst == graph.resolve_node_id(entity.dst)
        and (key := entity.relation_key()) not in graph._edge_keys
    ):
        graph.edges.append(entity)
        graph._edge_keys.add(key)
        graph._edge_by_key[key] = entity
        return
    graph.add_edge(entity)


def renumber_graph(graph: Any, make_rewrite: RewriteFactory) -> Any:
    """*graph* (a decoded `SourceGraphSummary`) with its closure markers
    rewritten by *make_rewrite*; *graph* itself when it names no marker.
    Never mutates *graph*.

    Only an entity that spells a marker is encoded and built again. Encoding
    the whole graph held a second and a third copy of it for a rewrite that
    reaches a few of its entities -- gigabytes on protobuf's."""
    if graph is None or not hasattr(graph, "to_dict"):
        return graph
    marked = {
        id(entity): _Marked(entity.to_dict())
        for entity in (*graph.nodes, *graph.edges)
        if _entity_hinted(entity)
    }
    if not marked and not _hinted(str(getattr(graph, "identity_aliases", ""))):
        return graph
    shell = copy.copy(graph)
    shell.nodes, shell.edges = [], []
    head = _Marked(shell.to_dict())
    strings = [s for part in (head, *marked.values()) for s in part.strings]
    make = make_rewrite(strings) if strings else None
    if make is None:
        return graph
    # One rewrite per distinct marker-bearing string; the rest pass through.
    changed = {s: new for s in dict.fromkeys(strings) if (new := make(s)) != s}
    if not changed:
        return graph

    fields = head.rewritten(changed) or json.loads(head.text)
    # Content-derived: recomputed from the renumbered nodes and edges.
    fields.pop("graph_id", None)
    new = type(graph).from_parts(fields, (), ())
    for entity in (*graph.nodes, *graph.edges):
        part = marked.pop(id(entity), None)
        document = None if part is None else part.rewritten(changed)
        if document is None:
            _register_copy(new, _own_copy(entity))
        elif hasattr(entity, "id"):
            new.add_node(type(entity).from_dict(document))
        else:
            new.add_edge(type(entity).from_dict(document))
    if fields.get("entity_resolver"):
        new.resolve_entities()
    return new.finalize()


def _wire_markers(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        if _hinted(value):
            yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str) and _hinted(key):
                yield key
            yield from _wire_markers(item)
    elif isinstance(value, list):
        for item in value:
            yield from _wire_markers(item)


def _wrap(
    cell: PendingGraph, decoder: Any, make_rewrite: RewriteFactory
) -> PendingGraph:
    if type(decoder) is GraphPayloadDecoder and decoder.normalize is None:

        def normalize(payload: dict[str, Any], graph: Any) -> Any:
            # The compact table interns identities and labels. Include the
            # remaining fields too: nested fact values and alias keys may
            # carry a spelling absent from the string table.
            if (
                is_graph_table(payload)
                and make_rewrite(list(dict.fromkeys(_wire_markers(payload)))) is None
            ):
                return graph
            return renumber_graph(graph, make_rewrite)

        return PendingGraph(GraphPayloadDecoder(decoder.load_payload, normalize))

    def decode() -> Any:
        return renumber_graph(cell.resolve(), make_rewrite)

    return PendingGraph(decode)


def renumber_snapshot_graphs(snapshot: Any, make_rewrite: RewriteFactory) -> None:
    """Renumber *snapshot*'s graph (and ``build_source.source_graph`` when it
    is a distinct graph) in place with *make_rewrite*: a still-pending stored
    graph on first decode, a decoded one now."""
    build_source = getattr(snapshot, "build_source", None)
    targets: list[tuple[Any, str]] = [(snapshot, "surface_graph")]
    if build_source is not None:
        targets.append((build_source, "source_graph"))
    replaced: dict[int, Any] = {}
    for owner, name in targets:
        raw = owner.__dict__.get(name)
        if raw is None:
            continue
        key = id(raw)
        if key not in replaced:
            if type(raw) is PendingGraph and not raw.decoded:
                replaced[key] = _wrap(raw, pending_decoder(owner, name), make_rewrite)
            else:
                value = raw.resolve() if type(raw) is PendingGraph else raw
                replaced[key] = renumber_graph(value, make_rewrite)
        new = replaced[key]
        if new is raw:
            continue
        if type(new) is PendingGraph:
            set_pending_graph(owner, name, new)
        else:
            setattr(owner, name, new)
