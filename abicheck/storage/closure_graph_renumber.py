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
renumbering runs when it decodes; nothing is decoded at load. The wrapped
decode and an eager one are the same function -- decode, then rewrite the
graph's ``to_dict`` form and decode that -- so the two cannot differ.
"""

from __future__ import annotations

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


def _may_hold(graph: Any) -> bool:
    """Whether any node or edge of *graph* can spell a marker -- a cheap
    pre-check, so the common marker-free graph is never re-encoded. Retained
    ``facts`` are scanned too: a fact can keep a spelling its entity's
    resolved ``attrs`` no longer show."""
    for node in getattr(graph, "nodes", ()):
        if (
            _hinted(node.id)
            or _hinted(node.label)
            or _hinted(str(node.attrs))
            or _hinted(str(getattr(node, "facts", "")))
        ):
            return True
    for edge in getattr(graph, "edges", ()):
        if (
            _hinted(edge.src)
            or _hinted(edge.dst)
            or _hinted(str(edge.attrs))
            or _hinted(str(getattr(edge, "facts", "")))
        ):
            return True
    return _hinted(str(getattr(graph, "identity_aliases", "")))


def renumber_graph(graph: Any, make_rewrite: RewriteFactory) -> Any:
    """*graph* (a decoded `SourceGraphSummary`) with its closure markers
    rewritten by *make_rewrite*; *graph* itself when it names no marker.
    Never mutates *graph*."""
    if graph is None or not hasattr(graph, "to_dict") or not _may_hold(graph):
        return graph
    # Walked as JSON text, the graph's storage form, so the search and the
    # splice run in C; a stored graph already took this round trip.
    text = json.dumps(graph.to_dict(), ensure_ascii=False)
    spans = _marker_spans(text)
    if not spans:
        return graph
    # Every token decoded in one parse, as the elements of a JSON array.
    strings: list[str] = json.loads("[" + ",".join(text[a:b] for a, b in spans) + "]")
    make = make_rewrite(strings)
    if make is None:
        return graph
    # One rewrite per distinct marker-bearing string; the rest pass through.
    changed = {s: new for s in dict.fromkeys(strings) if (new := make(s)) != s}
    if not changed:
        return graph
    pieces: list[str] = []
    cursor = 0
    for (a, b), old in zip(spans, strings, strict=True):
        if old in changed:
            pieces += (text[cursor:a], json.dumps(changed[old], ensure_ascii=False))
            cursor = b
    pieces.append(text[cursor:])
    rewritten = json.loads("".join(pieces))
    # Content-derived: recomputed from the renumbered nodes and edges.
    rewritten.pop("graph_id", None)
    rewritten.pop("indexes", None)
    return type(graph).from_dict(rewritten)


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
