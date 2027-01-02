# SPDX-License-Identifier: Apache-2.0
"""One pass over a clang AST that its readers share.

Most readers of the tree act on a few node kinds and need, besides the node,
only what encloses it: the scope, the template parameters, the declaring file.
Each used to walk the whole tree for that (2.5 million nodes on a large C++
library, once per reader). :class:`TreeIndex` walks it once and answers:

* :meth:`TreeIndex.positions` -- the nodes of some kinds, in document order;
* :meth:`TreeIndex.paths` -- the tree cut down to the nodes of some kinds and
  their ancestors, for a reader that derives a context on the way down;
* :meth:`TreeIndex.file_at` -- the file in effect at a node. Clang states a
  file only where it changes, so a reader that skips nodes cannot carry it
  along; document order says which node stated it last.

A position is a node's place in document order (the root is 0). The index
holds the nodes themselves, so it must go when the tree does:
:func:`shared_tree_index` keeps one only inside :func:`tree_index_scope`.
"""

from __future__ import annotations

from array import array
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from contextvars import ContextVar
from itertools import compress
from typing import Any

from ....model.execution_cache import request_key
from ....model.execution_cache_scoped import ScopedCache
from .ast_inner import ast_inner

__all__ = [
    "TreeIndex",
    "TreePaths",
    "document_part_scope",
    "shared_tree_index",
    "tree_index_scope",
]

_Node = dict[str, Any]
#: A reader's own ``(node, current) -> file``: *current* exactly when the
#: node states no file.
FileReader = Callable[[_Node, str], str]


class TreePaths:
    """The part of a tree that leads to some of its nodes."""

    def __init__(self, tree: TreeIndex, kinds: frozenset[str]) -> None:
        # Not *tree* itself: it keeps its paths, and a cycle would hold the
        # nodes until a full collection.
        self.nodes = tree.nodes
        self.parents = parents = tree.parents
        self._children: dict[int, list[int]] = {}
        if kinds.isdisjoint(tree.by_kind):
            return  # Most declarations of a C header lead nowhere.
        on_path = bytearray(len(parents))
        for kind in kinds:
            for position in tree.by_kind.get(kind, ()):
                while position >= 0 and not on_path[position]:
                    on_path[position] = 1
                    position = parents[position]
        children: defaultdict[int, list[int]] = defaultdict(list)
        for position in compress(range(1, len(parents)), on_path[1:]):
            children[parents[position]].append(position)
        self._children = dict(children)

    def children(self, position: int) -> Sequence[int]:
        """The children of the node at *position* that are on a path."""
        return self._children.get(position, ())


class TreeIndex:
    """The nodes of one tree in document order. A child that is not an object
    is left out; an ``inner`` that is not a list is refused (``ast_inner``)."""

    def __init__(
        self, root: _Node, before: Mapping[FileReader, str] | None = None
    ) -> None:
        """*before* is the file in effect before *root*, as each reader sees it
        (none for a whole document)."""
        self.nodes: list[_Node] = []
        self.parents = array("i")
        self.by_kind: dict[str, array[int]] = {}
        self._before = before or {}
        self._files: dict[FileReader, dict[int, str]] = {}
        self._paths: dict[frozenset[str], TreePaths] = {}
        nodes, parents, by_kind = self.nodes, self.parents, self.by_kind
        pending: list[tuple[_Node, int]] = [(root, -1)]
        while pending:
            node, parent = pending.pop()
            position = len(nodes)
            nodes.append(node)
            parents.append(parent)
            kind = str(node.get("kind", ""))
            if (found := by_kind.get(kind)) is None:
                found = by_kind[kind] = array("i")
            found.append(position)
            if children := ast_inner(node):
                pending.extend(
                    [(c, position) for c in reversed(children) if isinstance(c, dict)]
                )

    def positions(self, kinds: Iterable[str]) -> list[int]:
        """Where the nodes of *kinds* are, in document order."""
        found: list[int] = []
        for kind in frozenset(kinds):
            found.extend(self.by_kind.get(kind, ()))
        found.sort()
        return found

    def paths(self, kinds: Iterable[str]) -> TreePaths:
        """The tree cut down to the nodes of *kinds* and their ancestors."""
        wanted = frozenset(kinds)
        if (known := self._paths.get(wanted)) is None:
            known = self._paths[wanted] = TreePaths(self, wanted)
        return known

    def ancestors(self, position: int) -> list[_Node]:
        """What encloses the node, outermost first."""
        found: list[_Node] = []
        while (position := self.parents[position]) >= 0:
            found.append(self.nodes[position])
        found.reverse()
        return found

    def file_at(self, position: int, read: FileReader) -> str:
        """The file in effect at the node, its own if it states one."""
        known = self._files.setdefault(read, {})
        nodes = self.nodes
        at = position
        while at >= 0:
            if (file := known.get(at)) is not None or (file := read(nodes[at], "")):
                break
            at -= 1
        else:
            file = self._before.get(read, "")
        if at != position:
            known[position] = file
        return file

    def files_after(self, readers: Iterable[FileReader]) -> dict[FileReader, str]:
        """The file in effect after the last node, for the document's next part."""
        return {read: self.file_at(len(self.nodes) - 1, read) for read in readers}


_TREES: ScopedCache = ScopedCache("extract.headers.clang.tree_index")


def tree_index_scope(*, own: bool = False) -> AbstractContextManager[None]:
    """Share one index per tree inside the block, which pins the tree. An inner
    block joins the outer one unless *own*: then its indexes go when it ends."""
    return _TREES.scope(own=own)


#: The streamed part of a document and the files in effect before it. Kept
#: beside the cache, which reference mode bypasses.
_PART: ContextVar[tuple[_Node, Mapping[FileReader, str]] | None] = ContextVar(
    "extract.headers.clang.tree_index.part", default=None
)


def shared_tree_index(root: _Node) -> TreeIndex:
    """The index of *root*, whose tree must not change inside the scope."""
    part = _PART.get()
    before = part[1] if part is not None and part[0] is root else None
    index: TreeIndex = _TREES.get_or_compute(
        request_key(tree=id(root)), lambda: TreeIndex(root, before), pin=root
    )
    return index


@contextmanager
def document_part_scope(
    root: _Node, before: Mapping[FileReader, str]
) -> Iterator[TreeIndex]:
    """A scope of its own for *root*, one part of a document that is read in
    parts. *before*: see :class:`TreeIndex`."""
    token = _PART.set((root, before))
    try:
        with tree_index_scope(own=True):
            yield shared_tree_index(root)
    finally:
        _PART.reset(token)
