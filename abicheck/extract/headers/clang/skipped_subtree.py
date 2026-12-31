# SPDX-License-Identifier: Apache-2.0
"""The file clang's location encoding names after a subtree nobody reads.

Clang's JSON writes ``loc.file`` only where it changes, so a walk that skips a
subtree must still learn the last file written in it, or the next sibling is
misfiled. Reading the subtree in order for that visited every expression of
every function body, once per walk. The last file written is found from the
end instead: the nodes are asked in reverse document order and the first
answer is the one the forward walk would have ended with. Nearly every node
states a location, so the answer is a few nodes away.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

from .ast_inner import ast_inner

__all__ = ["file_after_children"]


def file_after_children(
    node: dict[str, Any], file: str, read: Callable[[dict[str, Any], str], str]
) -> str:
    """The file in effect after the children of *node*, *file* being the one
    before them.

    *read* is the walk's own ``(node, current) -> file``. It must answer
    *current* exactly when the node states no file.
    """
    # Each entry is a node and its children still to ask, last first. A node
    # is asked after its children, because its own location precedes them.
    stack: list[tuple[dict[str, Any] | None, Iterator[Any]]] = [
        (None, reversed(ast_inner(node)))
    ]
    while stack:
        current, children = stack[-1]
        for child in children:
            if isinstance(child, dict):
                stack.append((child, reversed(ast_inner(child))))
                break
        else:
            stack.pop()
            if current is not None and (found := read(current, "")):
                return found
    return file
