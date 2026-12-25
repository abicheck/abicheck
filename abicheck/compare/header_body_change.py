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

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.source_graph_coverage import HEADER_BODY_HASH_ATTR, same_header_body
from ..model.source_graph_query import is_public_dependency_node

if TYPE_CHECKING:
    from ..model.source_graph import SourceGraphSummary


def _public_bodies(graph: SourceGraphSummary) -> dict[str, tuple[str, str]]:
    """Node id -> (label, fingerprint) of every public body with a fingerprint."""
    node_by_id = {n.id: n for n in graph.nodes}
    exported = {e.src for e in graph.edges if e.kind == "SOURCE_DECL_MAPS_TO_SYMBOL"}
    return {
        n.id: (n.label or n.id, str(n.attrs[HEADER_BODY_HASH_ATTR]))
        for n in graph.nodes
        if n.attrs.get(HEADER_BODY_HASH_ATTR)
        and is_public_dependency_node(n.id, node_by_id, exported)
    }


def header_body_change_findings(
    old: SourceGraphSummary, new: SourceGraphSummary, reported: Collection[str] = ()
) -> list[Change]:
    """``INLINE_BODY_CHANGED`` for each public body that differs on both sides.

    *reported* holds the labels of the bodies a dependency finding covers.
    """
    before, after = _public_bodies(old), _public_bodies(new)
    return [
        Change(
            kind=ChangeKind.INLINE_BODY_CHANGED,
            symbol=label,
            description=(
                f"The body of public declaration {label!r} is written in a header "
                "and changed. Consumers that compiled the old body keep it until "
                "they are rebuilt."
            ),
            old_value=old_print,
            new_value=new_print,
            source_location="[L2_HEADER_GRAPH]",
        )
        for body in sorted(before.keys() & after.keys())
        for label, new_print in [after[body]]
        for old_print in [before[body][1]]
        if label not in reported and not same_header_body(old_print, new_print)
    ]
