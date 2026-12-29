# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""Whether a private member class is handed out, over any friendship graph.

Two classes that befriend each other made the search walk between them for ever
(protobuf's headers with CastXML). The oracle is the closure written as a fixed
point over the plain description the XML was made from."""

from __future__ import annotations

import random
from xml.etree.ElementTree import Element, SubElement

import pytest

from abicheck.extract.headers.castxml import location
from abicheck.extract.headers.castxml.context import CastxmlParserContext


def _library(
    friends: list[set[int]], returns: list[set[tuple[int, bool]]]
) -> tuple[CastxmlParserContext, list[Element]]:
    """Class ``i`` holds a private class ``P<i>``, befriends ``friends[i]`` and has a
    public method returning each ``P<j>`` (or ``Box<P<j>>``) of ``returns[i]``."""
    root = Element("CastXML")
    SubElement(root, "Namespace", id="_1", name="::")
    makers = []
    for i, given in enumerate(returns):
        members = [f"_p{i}"]
        SubElement(
            root, "Class", id=f"_p{i}", name=f"P{i}", context=f"_c{i}", access="private"
        )
        makers.append(
            SubElement(
                root,
                "Constructor",
                id=f"_m{i}",
                name=f"P{i}",
                context=f"_p{i}",
                access="public",
                artificial="1",
            )
        )
        SubElement(root, "Class", id=f"_b{i}", name=f"Box<O::P{i}>", context="_1")
        for j, boxed in sorted(given):
            ident = f"_f{i}_{j}_{int(boxed)}"
            SubElement(
                root,
                "Method",
                id=ident,
                name="get",
                returns=f"_b{j}" if boxed else f"_p{j}",
                context=f"_c{i}",
                access="public",
            )
            members.append(ident)
        SubElement(
            root,
            "Class",
            id=f"_c{i}",
            name=f"C{i}",
            context="_1",
            members=" ".join(members),
            befriending=" ".join(f"_c{j}" for j in sorted(friends[i])),
        )
    ctx = CastxmlParserContext(root, set(), set())
    ctx.build_id_map()
    return ctx, makers


def _given_out(
    friends: list[set[int]], returns: list[set[tuple[int, bool]]], private: int
) -> bool:
    reached = {private}
    while (grown := reached.union(*(friends[i] for i in reached))) != reached:
        reached = grown
    return any(j == private for i in reached for j, _ in returns[i])


@pytest.mark.timeout(60)
@pytest.mark.parametrize("seed", range(40))
def test_the_search_answers_as_the_closure_does(seed: int) -> None:
    rng = random.Random(seed)
    size = rng.randrange(1, 14)
    friends = [
        {rng.randrange(size) for _ in range(rng.randrange(4))} for _ in range(size)
    ]
    returns = [
        {(rng.randrange(size), rng.random() < 0.5) for _ in range(rng.random() < 0.4)}
        for _ in range(size)
    ]
    ctx, makers = _library(friends, returns)
    for i, maker in enumerate(makers):
        assert location.in_private_class(ctx, maker) is not _given_out(
            friends, returns, i
        )


@pytest.mark.timeout(60)
@pytest.mark.parametrize("size", [2, 60])
def test_each_member_is_read_once_for_all_private_classes(
    monkeypatch: pytest.MonkeyPatch, size: int
) -> None:
    read: list[str] = []
    real = location._mentioned_types

    def counted(ctx: CastxmlParserContext, el: Element) -> set[str]:
        read.append(el.get("id", ""))
        return real(ctx, el)

    monkeypatch.setattr(location, "_mentioned_types", counted)
    everyone = [set(range(size))] * size
    ctx, makers = _library(everyone, [{((i + 1) % size, False)} for i in range(size)])
    assert not any(location.in_private_class(ctx, maker) for maker in makers)
    assert 0 < len(read) == len(set(read))
