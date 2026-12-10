# SPDX-License-Identifier: Apache-2.0
"""Fold callback registrations and indirect calls into possible dispatch edges."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..model.graph_facts import CONF_REDUCED, GraphEdge

if TYPE_CHECKING:
    from ..model.source_graph import SourceGraphSummary

EDGE_DECL_TAKES_ADDRESS_OF = "DECL_TAKES_ADDRESS_OF"
EDGE_DECL_REGISTERS_CALLBACK = "DECL_REGISTERS_CALLBACK"
EDGE_CALLBACK_MAY_INVOKE = "CALLBACK_MAY_INVOKE"

RESOLUTION_OVERAPPROX = "overapprox"

# ── Part A: CALLBACK_MAY_INVOKE ─────────────────────────────────────────────


@dataclass
class CallbackDispatchResult:
    """What one :func:`augment_graph_with_callback_invocations` pass did."""

    function_pointer_call_edges_seen: int = 0
    dispatch_edges_added: int = 0


def augment_graph_with_callback_invocations(
    graph: SourceGraphSummary,
) -> CallbackDispatchResult:
    """Fold ``CALLBACK_MAY_INVOKE`` edges into *graph* (Part A -- see the
    module docstring for the full join and its "no fact for an unregistered
    slot" rule). Pure graph transformation: reads ``DECL_CALLS_DECL``/
    ``DECL_REGISTERS_CALLBACK``/``DECL_TAKES_ADDRESS_OF`` edges *graph
    already carries*, mints no new node."""
    result = CallbackDispatchResult()

    # slot decl id -> [(registered function decl id, registration edge kind)]
    registrants_of: dict[str, list[tuple[str, str]]] = {}
    for e in graph.edges:
        if e.kind in (EDGE_DECL_REGISTERS_CALLBACK, EDGE_DECL_TAKES_ADDRESS_OF):
            registrants_of.setdefault(e.dst, []).append((e.src, e.kind))

    # Snapshot before folding: this loop calls graph.add_edge() below, and
    # every edge it adds is itself kind CALLBACK_MAY_INVOKE -- always
    # rejected by the "!= DECL_CALLS_DECL" guard above, so iterating the
    # live list is safe today, but a future edge kind that passed the guard
    # would feed the loop its own output (Codex review, fresh evidence).
    for e in list(graph.edges):
        if e.kind != "DECL_CALLS_DECL":
            continue
        if e.resolved.get("call_kind") != "function_pointer":
            continue
        result.function_pointer_call_edges_seen += 1
        candidates = registrants_of.get(e.dst)
        if not candidates:
            continue  # unregistered slot: no fact to represent (see docstring)
        for fn_id, registration_kind in candidates:
            before = len(graph.edges)
            graph.add_edge(
                GraphEdge(
                    src=e.src,
                    dst=fn_id,
                    kind=EDGE_CALLBACK_MAY_INVOKE,
                    provenance="callback_graph",
                    confidence=CONF_REDUCED,
                    attrs={
                        "resolution": RESOLUTION_OVERAPPROX,
                        "slot": e.dst,
                        # The same caller can reach the same registered
                        # function through two DIFFERENT slots (`a` and `b`
                        # both hold `h`) -- without a role, both edges share
                        # the identical (src, dst, kind) relation_key
                        # (ADR-046 D1) and SourceGraphSummary.add_edge's
                        # dedup-on-relation-key collapses the second into
                        # the first, silently dropping one real dispatch
                        # path (Codex review, fresh evidence; reproduced
                        # empirically: only 1 of 2 expected edges survived).
                        # The slot id is itself the natural role here.
                        "role": e.dst,
                        "registration_kind": registration_kind,
                    },
                )
            )
            result.dispatch_edges_added += len(graph.edges) - before

    return result
