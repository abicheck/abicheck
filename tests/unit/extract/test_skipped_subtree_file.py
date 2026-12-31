# SPDX-License-Identifier: Apache-2.0
"""A walk that skips a subtree still learns the last file clang wrote in it."""

from __future__ import annotations

import random
from typing import Any

import pytest

from abicheck.extract.headers.clang.ast_inner import MalformedClangAstError
from abicheck.extract.headers.clang.context import node_file
from abicheck.extract.headers.clang.skipped_subtree import file_after_children
from abicheck.extract.headers.std_reexports import _loc_file

_FILES = (None, "", "a.h", "b.h", "c.h")


def _spot(rng: random.Random) -> dict[str, Any]:
    file = rng.choice(_FILES)
    return {} if file is None else {"file": file, "offset": 1}


def _tree(rng: random.Random, depth: int) -> Any:
    if rng.random() < 0.05:
        return rng.choice((None, "text"))
    node: dict[str, Any] = {"kind": "Stmt"}
    if rng.random() < 0.5:
        node["loc"] = _spot(rng)
        for key in ("spellingLoc", "expansionLoc"):
            if rng.random() < 0.3:
                node["loc"][key] = _spot(rng)
    if rng.random() < 0.5:
        node["range"] = {"begin": _spot(rng), "end": {"expansionLoc": _spot(rng)}}
    if depth and rng.random() < 0.8:
        node["inner"] = [_tree(rng, depth - 1) for _ in range(rng.randrange(4))]
    elif rng.random() < 0.3:
        node["inner"] = None
    return node


def _forward(node: dict[str, Any], file: str, read: Any) -> str:
    """The oracle: every node below *node*, in document order."""
    for child in node.get("inner") or ():
        if isinstance(child, dict):
            file = _forward(child, read(child, file), read)
    return file


@pytest.mark.parametrize("read", [node_file, _loc_file])
@pytest.mark.parametrize("before", ["", "start.h"])
def test_answers_what_the_forward_walk_ends_with(read: Any, before: str) -> None:
    for seed in range(1500):
        rng = random.Random(seed)
        tree = {"kind": "Root", "inner": [_tree(rng, 4) for _ in range(3)]}
        assert file_after_children(tree, before, read) == _forward(tree, before, read)


def test_a_body_that_states_its_file_is_not_read_in_full() -> None:
    asked = 0

    def read(node: dict[str, Any], current: str) -> str:
        nonlocal asked
        asked += 1
        return node_file(node, current)

    leaf = {"loc": {"file": "a.h"}}
    body = {"inner": [{**leaf, "inner": [dict(leaf)] * 1000} for _ in range(1000)]}
    assert file_after_children(body, "", read) == "a.h"
    assert asked == 1


def test_neither_depth_nor_a_malformed_tail_is_hidden() -> None:
    deep: dict[str, Any] = {"loc": {"file": "deep.h"}}
    for _ in range(50_000):
        deep = {"inner": [deep]}
    assert file_after_children(deep, "", node_file) == "deep.h"
    with pytest.raises(MalformedClangAstError):
        file_after_children({"inner": [{"inner": "text"}]}, "", node_file)
