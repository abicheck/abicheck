# SPDX-License-Identifier: Apache-2.0
"""Rewrites made for GDAL-sized debug surfaces answer what they replaced.

Each oracle restates the replaced code (a character loop, a linear scan, a
sorted tuple) instead of calling the new path.
"""

from __future__ import annotations

import copy
import json
import pickle
from dataclasses import dataclass, fields, replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given, settings, strategies as st

from abicheck.compare.type_map_pair import TypeMap
from abicheck.compare.type_spelling_index import index_spellings, qualified_spellings
from abicheck.contract_context_io import (
    contract_evidence_from_dict,
    contract_evidence_to_dict,
)
from abicheck.contract_evidence import TypeGraphSnapshot
from abicheck.model.fact import Fact, FactStatus
from abicheck.model.identity import EntityId
from abicheck.model.namespace_spelling import namespace_suffix_spellings
from abicheck.model.occurrence import OccurrenceId
from abicheck.model.semantic_ir import CanonicalEntity
from abicheck.model.slot_state import bound_slot_state
from abicheck.model.specialization_spelling import split_top_level
from abicheck.model.type_spelling_resolve import normalize_spelling, split_components
from abicheck.policy.contract_graph_encoding import type_graph_parts, type_graph_to_dict

_names = st.lists(
    st.sampled_from(
        ["a", "B", "ns", "::", ":", "<", ">", ",", " ", "\t", "*", "&", "("]
    ),
    max_size=14,
).map("".join)


def _suffixes_by_character(identity: str) -> list[str]:
    depth, splits, i = 0, [0], 0
    while i < len(identity):
        if identity[i] == "<":
            depth += 1
        elif identity[i] == ">":
            depth = max(0, depth - 1)
        elif depth == 0 and identity.startswith("::", i):
            i += 2
            splits.append(i)
            continue
        i += 1
    return [identity[s:] for s in splits]


def _components_by_character(name: str) -> list[str]:
    if "<" not in name:
        return [p.strip() for p in name.split("::") if p.strip()]
    parts, depth, start, i = [], 0, 0, 0
    while i < len(name):
        if name[i] == "<":
            depth += 1
        elif name[i] == ">":
            depth -= 1
        elif depth == 0 and name.startswith("::", i):
            parts.append(name[start:i])
            i += 2
            start = i
            continue
        i += 1
    return [p.strip() for p in [*parts, name[start:]] if p.strip()]


def _normalized_by_token(text: str) -> str:
    """Drop whitespace beside punctuation; one space after each comma."""
    out, i, text = "", 0, text.strip()
    while i < len(text):
        token = "::" if text.startswith("::", i) else text[i]
        i += len(token)
        if token in ("::", "<", ">", ",", "*", "&"):
            out = out.rstrip() + token
            while i < len(text) and text[i].isspace():
                i += 1
        else:
            out += token
    return out.replace(",", ", ")


@settings(max_examples=1500, deadline=None)
@given(_names)
def test_spelling_scans_match_the_character_loops(name: str) -> None:
    assert namespace_suffix_spellings(name) == _suffixes_by_character(name)
    assert split_components(name) == _components_by_character(name)
    assert normalize_spelling(name) == _normalized_by_token(name)


@given(st.text(st.sampled_from("ab<>()[],;'\""), max_size=12))
def test_a_text_without_the_separator_is_one_part(text: str) -> None:
    assert split_top_level(text, "=") == [text]


_leafed = st.lists(st.sampled_from(["A", "B", "ns", "C<x::A>"]), min_size=1, max_size=3)
_spelling = _leafed.map("::".join)
_types = st.lists(st.tuples(_spelling, st.none() | _spelling | st.just("")), max_size=8)


@settings(max_examples=300, deadline=None)
@given(_types, _spelling, st.sets(_spelling, max_size=2))
def test_the_spelling_index_matches_a_linear_scan(entries, asked, excludes) -> None:
    types = [SimpleNamespace(name=n, qualified_name=q) for n, q in entries]
    index = index_spellings(types)
    assert (asked in index.qualified_names) == any(
        t.qualified_name == asked for t in types
    )
    leaf = asked.rsplit("::", 1)[-1]
    alternative = any(
        c and c not in excludes and c.rsplit("::", 1)[-1] == leaf
        for t in types
        for c in (t.name, t.qualified_name)
    )
    assert (not index.by_leaf.get(leaf, frozenset()) <= excludes) == alternative


def test_a_type_map_keeps_its_index_and_a_plain_dict_is_read_afresh() -> None:
    first = SimpleNamespace(name="A", qualified_name="ns::A")
    kept = TypeMap([first])
    assert qualified_spellings(kept) is qualified_spellings(kept)
    plain = {"ns::A": first}
    assert qualified_spellings(plain) == qualified_spellings(kept)
    plain["B"] = SimpleNamespace(name="B", qualified_name=None)
    assert "B" in qualified_spellings(plain).by_leaf


def _pickled(value):  # type: ignore[no-untyped-def]
    """*value* as the other side's process would receive it."""
    return pickle.loads(pickle.dumps(value))  # nosec B301 - our own bytes


_node = st.sampled_from(
    ["decl://a b", "name:x", "type://é", "type://ns::T<int, 2>", "z"]
)


@settings(max_examples=300, deadline=None)
@given(st.lists(_node, max_size=6), st.lists(st.tuples(_node, _node), max_size=9))
def test_a_graph_survives_every_persisted_form(nodes, edges) -> None:
    graph = TypeGraphSnapshot(nodes, edges)
    assert graph.nodes == tuple(sorted(set(nodes)))
    assert graph.edges == tuple(sorted(set(edges)))
    written = type_graph_to_dict(graph, 3)
    # An endpoint that is no node is kept apart from the nodes.
    assert set(written.get("unlisted_nodes", ())) == {
        n for e in edges for n in e
    } - set(nodes)
    read = type_graph_parts(
        written["nodes"], written.get("unlisted_nodes", ()), written["edges"]
    )
    assert TypeGraphSnapshot(*read) == graph
    # Evidence schemas 1 and 2 wrote each edge as a pair of names.
    old = type_graph_parts(list(graph.nodes), (), [list(e) for e in graph.edges])
    assert TypeGraphSnapshot(*old) == graph
    for other in (copy.deepcopy(graph), _pickled(graph)):
        assert (other, other.nodes, other.edges) == (graph, graph.nodes, graph.edges)


def test_a_block_is_written_in_the_form_its_version_names() -> None:
    """A context read from a schema-1 report goes back out as it was read, not
    as schema 1 with schema 3's edges."""
    fixture = Path(__file__).parent / "fixtures/contract_context_v1/report_public.json"
    stored = json.loads(fixture.read_text(encoding="utf-8"))["contract_context"][
        "contract_evidence"
    ]
    block = contract_evidence_from_dict(stored)
    written = contract_evidence_to_dict(block)
    graphs = [[p["type_graph"] for p in doc["providers"]] for doc in (stored, written)]
    assert written["schema_version"] == stored["schema_version"] == 1
    assert graphs[0] == graphs[1] and any(g["edges"] for g in graphs[1])
    current = contract_evidence_to_dict(replace(block, schema_version=3))
    assert contract_evidence_from_dict(current).providers == block.providers
    assert all(
        isinstance(e, str)
        for p in current["providers"]
        for e in p["type_graph"]["edges"]
    )


@pytest.mark.parametrize("entry", ["0", "0 2", "-1 0", "0 x", "", "0 ²", "9"])
def test_an_edge_naming_no_node_is_refused(entry: str) -> None:
    with pytest.raises(ValueError, match="do not name nodes"):
        type_graph_parts(["a", "b"], (), [entry])


@pytest.mark.parametrize("cls", [Fact, EntityId, OccurrenceId, CanonicalEntity])
def test_a_bound_slot_state_is_the_dataclass_state(cls: type) -> None:
    """The same list ``dataclasses`` itself would write, so pickles written
    before and after read alike."""
    instance = object.__new__(cls)
    names = [f.name for f in fields(cls)]
    for i, name in enumerate(names):
        object.__setattr__(instance, name, i)
    assert instance.__getstate__() == [getattr(instance, n) for n in names]
    restored = object.__new__(cls)
    restored.__setstate__(list(range(len(names))))
    assert [getattr(restored, n) for n in names] == list(range(len(names)))


def test_a_fact_copies_and_pickles() -> None:
    fact = Fact(FactStatus.PARTIAL, ["a"], ("why",), producer="dwarf")
    for other in (_pickled(fact), copy.deepcopy(fact)):
        assert other == fact and other.value is not fact.value


def test_one_field_is_refused() -> None:
    @dataclass(frozen=True, slots=True)
    class One:
        only: int

    with pytest.raises(TypeError, match="at least two fields"):
        bound_slot_state(One)
