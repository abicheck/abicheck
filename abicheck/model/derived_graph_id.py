# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""``SourceGraphSummary.graph_id``, derived when it is first read.

Hashing takes seconds on a graph of a million edges. A graph is finalized once
per pass that adds to it, and a live comparison never reads the id at all.
"""

from __future__ import annotations

from typing import Any

__all__ = ["DerivedGraphId"]

_SLOT = "_graph_id"


class DerivedGraphId:
    """A ``str`` field: a value assigned to it is kept, and ``DERIVE`` is
    replaced by ``compute_graph_id()`` at the next read.

    The id is therefore of the graph as it is first read. A graph changed after
    that needs ``finalize`` again, as it always did."""

    #: What ``finalize`` assigns.
    DERIVE = "\0derive"

    def __get__(self, graph: Any, _owner: type | None = None) -> str:
        if graph is None:
            return ""  # the dataclass default: no id before ``finalize``
        value: str = graph.__dict__[_SLOT]
        if value == self.DERIVE:
            value = graph.__dict__[_SLOT] = graph.compute_graph_id()
        return value

    def __set__(self, graph: Any, value: str) -> None:
        graph.__dict__[_SLOT] = value
