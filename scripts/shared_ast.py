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

"""One parse and one walk per source file for the whole-tree gates.

A structural gate reads the whole repository with ``ast``, and most of them
read it several times: the ``repo_scan`` tests alone parsed 113,000 times for
some 5,000 different sources. :func:`install` makes ``ast.parse`` return the
same tree for the same source, and ``ast.walk`` remember the nodes of a module.
A gate also stops the garbage collector, which would visit the millions of
nodes kept again and again; trees hold no cycles, so it has nothing to free.

Only a short process that does nothing but read trees may call it, because the
trees are shared: a caller that changes a node changes it for everyone. The
gates call it when they run as a command, and ``tests/conftest.py`` for a run
that collects only ``repo_scan`` tests.
"""

from __future__ import annotations

import ast
import gc
from collections.abc import Iterator
from typing import Any

_PARSE, _WALK = ast.parse, ast.walk
_trees: dict[str, ast.Module] = {}
# Holds the shared trees only: a tree that nobody else keeps must be freed.
_nodes: dict[ast.AST, list[ast.AST] | None] = {}


def parse(source: Any, filename: Any = "<unknown>", *args: Any, **kwargs: Any) -> Any:
    """``ast.parse``. Only a module parsed with the default options is shared;
    *filename* matters to a syntax error alone, and an error is not kept."""
    if args or kwargs or type(source) is not str:
        return _PARSE(source, filename, *args, **kwargs)
    tree = _trees.get(source)
    if tree is None:
        tree = _trees[source] = _PARSE(source, filename)
        _nodes[tree] = None
        if len(_trees) % 250 == 0:
            gc.freeze()  # what is kept anyway needs no further visits
    return tree


def _descend(root: ast.AST) -> list[ast.AST]:
    """The nodes of ``ast.walk(root)``, in its order."""
    found = [root]
    for node in found:  # grows while it is read: breadth first
        for name in node._fields:
            value = getattr(node, name, None)
            if type(value) is list:
                found += [item for item in value if isinstance(item, ast.AST)]
            elif isinstance(value, ast.AST):
                found.append(value)
    return found


def walk(node: ast.AST) -> Iterator[ast.AST]:
    """``ast.walk`` of a tree that does not change while it is walked."""
    if node not in _nodes:
        return iter(_descend(node))
    nodes = _nodes[node]
    if nodes is None:
        nodes = _nodes[node] = _descend(node)
    return iter(nodes)


def walk_once(node: ast.AST) -> Iterator[ast.AST]:
    """:func:`walk` that keeps nothing."""
    return iter(_descend(node))


def install(share: bool = True, collect: bool = False) -> None:
    """Speed up ``ast`` for the rest of this process.

    Without *share* no tree is kept, for a gate whose worker processes would
    each hold the whole repository. *collect* leaves the garbage collector on,
    for a process that makes cycles of its own, as pytest does.
    """
    if not collect:
        gc.disable()
    if share:
        ast.parse, ast.walk = parse, walk  # type: ignore[assignment]
    else:
        ast.walk = walk_once  # type: ignore[assignment]
