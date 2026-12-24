# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Each side's source root, read out of the files the two graphs share.

A source graph records absolute paths and no source root. Two checkouts of one
tree therefore spell an unmoved ``a.cpp`` as ``/old/a.cpp`` and ``/new/a.cpp``.
:func:`~abicheck.model.root_relative_path.project_layout_spelling` drops the
checkout prefix only at an ``include``/``src``-like directory, so a file outside
one read as moved, and so did every file of two checkouts kept side by side
*under* a directory called ``src``.

The files both graphs record answer it: ``/old/include/api.h`` and
``/new/include/api.h`` end alike, and what is left in front of the common ending
is where each side's tree starts. A file is then compared by its path below that
root, so a real move (``/old/x/a.cpp`` to ``/new/y/a.cpp``) still differs.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Set as AbstractSet
from dataclasses import dataclass
from os.path import commonprefix

from abicheck.model.graph_facts import GraphNode

from ..extract.declaration_provenance import is_system_header
from ..model.graph_entity_identity import unresolved_evidence
from ..model.root_relative_path import (
    PROJECT_LAYOUT_MARKERS,
    RootRelativePath,
    is_absolute_spelling,
    project_layout_spelling,
)
from ..model.source_graph import SourceGraphSummary
from ..model.source_graph_query import (
    decl_declaring_file_sets,
    representative_declaring_files,
)

#: Node kinds whose label is the path of a project file.
_FILE_NODE_KINDS = frozenset({"header", "source"})

_Parts = tuple[str, ...]


def recorded_file(node: GraphNode) -> str:
    """The declaring path a node itself records, exactly as spelled."""
    return str(node.attrs.get("def_file") or node.attrs.get("file") or "")


@dataclass(frozen=True)
class SourceRoot:
    """One side's source root (``""`` when none could be established)."""

    path: str = ""

    def spell(self, path: str) -> str:
        """*path* as a comparison key: relative to this root when it lies
        below it, else :func:`project_layout_spelling`."""
        if self.path and is_absolute_spelling(path):
            below = RootRelativePath.relative_to(path, self.path)
            if below is not None and below.posix:
                return project_layout_spelling(below.posix)
        return project_layout_spelling(path)


def _project_files(graph: SourceGraphSummary) -> set[_Parts]:
    """The absolute, non-system file paths *graph* records, as segments."""
    spelled: set[str] = set()
    for node in graph.nodes:
        if node.kind in _FILE_NODE_KINDS:
            spelled.add(node.label)
        spelled.add(recorded_file(node))
    return {
        tuple(part for part in path.replace("\\", "/").split("/") if part != ".")
        for path in spelled
        if is_absolute_spelling(path) and not is_system_header(path)
    }


def _common_ending(old: _Parts, new: _Parts) -> int:
    count = 0
    for a, b in zip(reversed(old), reversed(new), strict=False):
        if a != b:
            break
        count += 1
    return count


def _crosses_a_layout_directory(old_root: _Parts, new_root: _Parts) -> bool:
    """Whether the two proposed roots differ in an ``include``/``src``-like
    directory: ``/old/src`` and ``/new/include`` are two places inside a tree, so
    the file that proposed them moved."""
    same = len(commonprefix([old_root, new_root]))
    differing = (*old_root[same:], *new_root[same:])
    return any(part.lower() in PROJECT_LAYOUT_MARKERS for part in differing)


def _below(files: Iterable[_Parts], root: _Parts) -> int:
    return sum(1 for path in files if path[: len(root)] == root)


def _root(parts: _Parts) -> SourceRoot:
    return SourceRoot("/".join(parts) or "/")


def source_roots(
    old_graph: SourceGraphSummary, new_graph: SourceGraphSummary
) -> tuple[SourceRoot, SourceRoot]:
    """The two sides' source roots; two empty ones when the graphs do not show
    different roots (one checkout compared with itself, or no file in common).

    Every old file is paired with the new file sharing its longest ending, and
    each pairing proposes one pair of roots. A moved file proposes a pair deeper
    than the real one, so the pair with the most files below it wins.
    """
    unknown = (SourceRoot(), SourceRoot())
    old_files, new_files = _project_files(old_graph), _project_files(new_graph)
    by_name: dict[str, list[_Parts]] = defaultdict(list)
    for path in sorted(new_files):
        by_name[path[-1]].append(path)
    proposed: set[tuple[_Parts, _Parts]] = set()
    paired = 0
    for old in old_files - new_files:
        candidates = by_name.get(old[-1])
        if not candidates:
            continue
        new = max(candidates, key=lambda path: _common_ending(old, path))
        shared = _common_ending(old, new)
        roots = old[:-shared], new[:-shared]
        paired += 1
        if not _crosses_a_layout_directory(*roots):
            proposed.add(roots)
    # Files at one absolute path on both sides mean one checkout, unless they
    # are only a shared dependency beside two differing trees.
    if not proposed or len(old_files & new_files) >= paired:
        return unknown
    old_root, new_root = max(
        sorted(proposed),
        key=lambda pair: _below(old_files, pair[0]) + _below(new_files, pair[1]),
    )
    return _root(old_root), _root(new_root)


class DeclaringFiles:
    """Where the declarations of two compared graphs are declared, each path
    spelled relative to its own side's source root."""

    def __init__(
        self,
        old_graph: SourceGraphSummary,
        new_graph: SourceGraphSummary,
        old_ids: AbstractSet[str] | None = None,
        new_ids: AbstractSet[str] | None = None,
    ) -> None:
        self._old_root, self._new_root = source_roots(old_graph, new_graph)
        self._old = _edge_files(old_graph, old_ids, self._old_root)
        self._new = _edge_files(new_graph, new_ids, self._new_root)

    def pair(self, old_node: GraphNode, new_node: GraphNode) -> tuple[str, str, bool]:
        """``(old file, new file, decided)`` for one matched pair.

        *decided* says the two files answer on their own, ahead of the path each
        node's identity carries: both sides declare the entity in one common
        file, or both files are spelled from a known source root (an identity is
        built for one side alone and knows none).
        """
        old_files = self._old.get(old_node.id, ())
        new_files = self._new.get(new_node.id, ())
        old_edge, new_edge = representative_declaring_files(old_files, new_files)
        if set(old_files) & set(new_files):
            return old_edge, new_edge, True
        old_own = self._old_root.spell(recorded_file(old_node))
        new_own = self._new_root.spell(recorded_file(new_node))
        if self._old_root.path:
            return old_own or old_edge, new_own or new_edge, True
        return old_edge or old_own, new_edge or new_own, False

    def same_occurrences(
        self, old_nodes: Iterable[GraphNode], new_nodes: Iterable[GraphNode]
    ) -> list[tuple[GraphNode, GraphNode]]:
        """Pairs of ``unresolved`` nodes built from the same evidence.

        A name two declarations share proves nothing about which one is meant, so
        each gets an id of its own that also carries its header's absolute path.
        Two checkouts then never share one, although nothing else differs.
        """
        old_keys = _occurrences(old_nodes, self._old_root)
        new_keys = _occurrences(new_nodes, self._new_root)
        return [
            (old[0], new_keys[key][0])
            for key, old in old_keys.items()
            if len(old) == 1 and len(new_keys.get(key, ())) == 1
        ]


def _occurrences(
    nodes: Iterable[GraphNode], root: SourceRoot
) -> dict[_Parts, list[GraphNode]]:
    out: dict[_Parts, list[GraphNode]] = defaultdict(list)
    for node in nodes:
        evidence = unresolved_evidence(node.id)
        if evidence:
            key = (root.spell(p) if is_absolute_spelling(p) else p for p in evidence)
            out[tuple(key)].append(node)
    return out


def _edge_files(
    graph: SourceGraphSummary, node_ids: AbstractSet[str] | None, root: SourceRoot
) -> dict[str, tuple[str, ...]]:
    """Every node's declaring files from its incoming ``SOURCE_DECLARES`` edges,
    sorted (header-only-graph ``source_decl`` nodes carry no ``def_file``, so
    without these a real cross-header move would never be seen). All of them,
    not the last edge scanned: see :func:`decl_declaring_file_sets` for why edge
    order must not pick the file.
    """
    return {
        nid: tuple(sorted({root.spell(f) for f in files}))
        for nid, files in decl_declaring_file_sets(graph, node_ids).items()
    }
