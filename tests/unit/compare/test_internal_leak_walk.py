# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""The leak walk expands each type once, and records what a walk that expands
it again for every entry point records."""

from __future__ import annotations

import collections
import random

import pytest

from abicheck.compare import internal_leak_paths as walk
from abicheck.model import RecordType, TypeField

_NAMES = ["A", "B", "C", "n::D", "n::E", "detail::F", "detail::G", "Alias", "Other"]


def _plain_walk(
    seeds: list[tuple[str, list[str]]],
    types: dict[str, RecordType],
    typedefs: dict[str, str],
) -> dict[str, list[list[str]]]:
    """Breadth first from each entry point, every type parsed where it is met."""

    def named(spelling: str) -> tuple[str, bool]:
        return spelling.rstrip("*"), spelling.endswith("*")

    paths: dict[str, list[list[str]]] = {}
    visited: set[tuple[str, str, bool]] = set()
    queue = collections.deque(seeds)
    while queue:
        name, path = queue.popleft()
        if name.startswith("detail::"):
            paths.setdefault(name, []).append([*path, name])
        key = (path[0], name, "indirect:edge" in path)
        if key in visited:
            continue
        visited.add(key)
        if name in typedefs:
            target, ptr = named(typedefs[name])
            if target != name:
                mark = ["indirect:edge"] if ptr else []
                queue.append((target, [*path, f"typedef:{name}", *mark]))
        if name in types:
            steps = [(f"base:{b}", b) for b in types[name].bases]
            steps += [(f"field:{f.name}", f.type) for f in types[name].fields]
            for step, spelling in steps:
                target, ptr = named(spelling)
                mark = ["indirect:edge"] if ptr else []
                queue.append((target, [*path, name, step, *mark]))
    return paths


def _surface(seed: int) -> tuple[dict[str, RecordType], dict[str, str]]:
    rng = random.Random(seed)
    types = {}
    for name in _NAMES[:7]:
        fields = [
            TypeField(name=f"m{i}", type=rng.choice(_NAMES) + rng.choice(["", "*"]))
            for i in range(rng.randrange(4))
        ]
        types[name] = RecordType(
            name=name,
            kind="class",
            fields=fields,
            bases=rng.sample(_NAMES[:7], rng.randrange(2)),
        )
    return types, {"Alias": rng.choice(_NAMES) + rng.choice(["", "*"])}


@pytest.mark.parametrize("seed", range(150))
def test_the_walk_records_what_a_plain_one_does(seed: int) -> None:
    types, typedefs = _surface(seed)
    seeds = [(n, [f"type:{n}"]) for n in _NAMES if "detail" not in n]
    found = walk._bfs_collect_paths(
        collections.deque((n, list(p), None, ()) for n, p in seeds),
        types,
        {},
        {"detail"},
        typedefs,
    )
    assert dict(found) == _plain_walk(seeds, types, typedefs)


def test_a_type_is_expanded_once_whatever_the_entry_points(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chain = [f"T{i}" for i in range(30)] + ["detail::End"]
    types = {
        a: RecordType(name=a, kind="class", fields=[TypeField(name="m", type=b)])
        for a, b in zip(chain, chain[1:], strict=False)
    }
    expanded: list[str] = []
    real = walk._enqueue_record_children
    monkeypatch.setattr(
        walk,
        "_enqueue_record_children",
        lambda rec, path, out: expanded.append(rec.name) or real(rec, path, out),
    )
    found = walk._bfs_collect_paths(
        collections.deque((n, [f"type:{n}"], None, ()) for n in chain[:-1]),
        types,
        {},
        {"detail"},
    )
    assert len(found["detail::End"]) == 30
    assert sorted(expanded) == sorted(chain[:-1])
