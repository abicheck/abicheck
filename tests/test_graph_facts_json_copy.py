"""`graph_facts._json_copy` is a drop-in for `copy.deepcopy` on attrs.

Oracle: `copy.deepcopy`. On random JSON-shaped values and on values holding
a tuple, a set and a StrEnum (the deepcopy fallback), the copy must equal
deepcopy's, and mutating the copy must never reach the original.
"""

from __future__ import annotations

import copy
import enum
import random

import pytest

from abicheck.model.graph_facts import GraphEdge, GraphNode, _json_copy


class _Kind(enum.StrEnum):
    A = "a"


def _value(rng: random.Random, depth: int = 0):
    pick = rng.randrange(9 if depth < 3 else 6)
    if pick == 0:
        return None
    if pick == 1:
        return rng.random() < 0.5
    if pick == 2:
        return rng.randint(-5, 5)
    if pick == 3:
        return rng.random()
    if pick == 4:
        return rng.choice(["", "x", "(lambda:a.h:1:2)"])
    if pick == 5:
        return rng.choice([(1, "t"), {1, 2}, _Kind.A])
    if pick in (6, 7):
        return {f"k{i}": _value(rng, depth + 1) for i in range(rng.randrange(4))}
    return [_value(rng, depth + 1) for _ in range(rng.randrange(4))]


def _containers(v, out):
    if isinstance(v, dict | list):
        out.append(v)
        for x in v.values() if isinstance(v, dict) else v:
            _containers(x, out)
    return out


@pytest.mark.parametrize("seed", range(200))
def test_json_copy_matches_deepcopy_and_shares_nothing_mutable(seed) -> None:
    v = _value(random.Random(seed))
    got = _json_copy(v)
    assert got == copy.deepcopy(v)
    assert type(got) is type(v)
    original_ids = {id(c) for c in _containers(v, [])}
    assert not original_ids & {id(c) for c in _containers(got, [])}


def test_node_and_edge_documents_do_not_alias_their_attrs() -> None:
    node = GraphNode(id="n", kind="decl", label="n", attrs={"l": [1, {"a": "b"}]})
    doc = node.to_dict()
    doc["attrs"]["l"][1]["a"] = "changed"
    assert node.attrs == {"l": [1, {"a": "b"}]}
    edge = GraphEdge(src="a", dst="b", kind="CALLS", attrs={"role": ["x"]})
    back = GraphEdge.from_dict(edge.to_dict())
    back.attrs["role"].append("y")
    assert edge.attrs == {"role": ["x"]}
