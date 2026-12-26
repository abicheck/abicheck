# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""``INLINE_BODY_CHANGED`` from the headers alone: a public body written in a
header does something else in the new version.

The header pass (:mod:`abicheck.buildsource.header_bodies`) stores a fingerprint
of every such body. A consumer compiled against the old header keeps the old
body, so this is a deployment risk: the consumer and the new library can run two
versions of one function. It is never a break, and it says nothing about which
consumers call the function.

A body whose dependencies changed as well is already reported by
:mod:`.consumer_compiled_dependency`, which names them; it is not reported twice.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import TYPE_CHECKING

from ..demangle import demangle
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.graph_facts import _decl_node_id
from ..model.source_graph_coverage import (
    HEADER_BODY_HASH_ATTR,
    HEADER_BODY_RUNS_ATTR,
    HEADER_HELPER_HASH_ATTR,
    changed_header_bodies,
    same_header_body,
)
from ..model.source_graph_query import is_public_dependency_node
from ..model.special_member_identity import split_demangled_signature
from .graph_risk_names import HEADER_GRAPH_LOCATION

if TYPE_CHECKING:
    from ..model.source_graph import SourceGraphSummary


_USES = frozenset({"DECL_CALLS_DECL", "DECL_REFERENCES_DECL"})

#: Node id -> (label, fingerprint) of a body.
_Bodies = dict[str, tuple[str, str]]


def _header_bodies(graph: SourceGraphSummary) -> tuple[_Bodies, _Bodies]:
    """The bodies with a fingerprint: those of public declarations, and those a
    client gets from a header it does not name."""
    node_by_id = {n.id: n for n in graph.nodes}
    exported = {e.src for e in graph.edges if e.kind == "SOURCE_DECL_MAPS_TO_SYMBOL"}
    public: _Bodies = {}
    private: _Bodies = {}
    for n in graph.nodes:
        known = is_public_dependency_node(n.id, node_by_id, exported)
        body = n.attrs.get(HEADER_BODY_HASH_ATTR)
        if known and body:
            public[n.id] = (n.label or n.id, str(body))
        elif helper := body or n.attrs.get(HEADER_HELPER_HASH_ATTR):
            if not known:
                private[n.id] = (n.label or n.id, str(helper))
    return public, private


def _changed(before: _Bodies, after: _Bodies) -> list[str]:
    return sorted(
        body
        for body in before.keys() & after.keys()
        if not same_header_body(before[body][1], after[body][1])
    )


def _runs(graph: SourceGraphSummary) -> dict[str, str]:
    return {
        n.id: str(runs)
        for n in graph.nodes
        if (runs := n.attrs.get(HEADER_BODY_RUNS_ATTR))
    }


def _through_private_bodies(
    old: SourceGraphSummary,
    new: SourceGraphSummary,
    public: Collection[str],
    private: tuple[_Bodies, _Bodies],
) -> dict[str, tuple[str, str, str]]:
    """Body -> the changed private body it is compiled with, nearest first: its
    name and both fingerprints."""
    callers: dict[str, set[str]] = {}
    for e in old.edges:
        if e.kind in _USES:
            target = old.resolve_node_id(e.dst)
            callers.setdefault(target, set()).add(old.resolve_node_id(e.src))
    found: dict[str, tuple[str, str, str]] = {}
    # A constructor or a destructor is run with no edge to it. A public one has
    # its own finding.
    left, right = _runs(old), _runs(new)
    for body in left.keys() & right.keys():
        for name in changed_header_bodies(left[body], right[body]):
            if _decl_node_id(name) not in public:
                found[body] = (demangle(name) or name, left[body], right[body])
                break
    before, after = private
    layer = {**found}
    for body in _changed(before, after):
        layer[body] = (after[body][0], before[body][1], after[body][1])
    while layer:
        above: dict[str, tuple[str, str, str]] = {}
        for body, changed in sorted(layer.items()):
            for caller in callers.get(body, ()):
                if caller not in found:
                    found[caller] = above[caller] = changed
        layer = above
    return found


def _full_name(body: str) -> str | None:
    """The name of a body with its scope: a label can be the last part only."""
    demangled = demangle(body.removeprefix(_decl_node_id("")))
    parts = split_demangled_signature(demangled) if demangled else None
    return parts[0] if parts else None


def header_body_change_findings(
    old: SourceGraphSummary, new: SourceGraphSummary, reported: Collection[str] = ()
) -> list[Change]:
    """``INLINE_BODY_CHANGED`` for each public body that differs on both sides.

    A body that is the same and calls a private one that is not is compiled into
    another function too, and only the public one can be named to a consumer.

    *reported* holds the labels of the bodies a dependency finding covers.
    """
    before, old_private = _header_bodies(old)
    after, new_private = _header_bodies(new)
    changed = _changed(before, after)
    findings = [
        Change(
            kind=ChangeKind.INLINE_BODY_CHANGED,
            symbol=label,
            qualified_name=_full_name(body),
            description=(
                f"The body of public declaration {label!r} is written in a header "
                "and changed. Consumers that compiled the old body keep it until "
                "they are rebuilt."
            ),
            old_value=old_print,
            new_value=new_print,
            source_location=HEADER_GRAPH_LOCATION,
        )
        for body in changed
        for label, new_print in [after[body]]
        for old_print in [before[body][1]]
        if label not in reported
    ]
    inner = _through_private_bodies(old, new, after, (old_private, new_private))
    for body in sorted((before.keys() & after.keys() & inner.keys()) - {*changed}):
        label = after[body][0]
        if label in reported:
            continue
        helper, old_print, new_print = inner[body]
        findings.append(
            Change(
                kind=ChangeKind.INLINE_BODY_CHANGED,
                symbol=label,
                qualified_name=_full_name(body),
                description=(
                    f"Public declaration {label!r} is written in a header and "
                    f"compiles in {helper!r}, whose body changed. "
                    "Consumers that compiled the old body keep it until they are "
                    "rebuilt."
                ),
                old_value=old_print,
                new_value=new_print,
                source_location=HEADER_GRAPH_LOCATION,
            )
        )
    return findings
