# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""What a graph reconciliation may say changed: the name, the file, or neither.

A call-graph node knows a file-local function by its mangled symbol and by an
absolute path. Neither is comparable as it stands: the symbol encodes the
parameter types too, and the path starts with the checkout.
"""

from __future__ import annotations

import itertools
from pathlib import Path

import pytest

from abicheck.buildsource.declaration_collisions import (
    INTERNAL_DECLARATION,
    internal_declaration,
)
from abicheck.buildsource.graph_reconcile import reconcile_graph_diff
from abicheck.buildsource.graph_source_roots import source_roots
from abicheck.buildsource.source_abi import SourceAbiTu, SourceEntity
from abicheck.buildsource.source_graph import GraphEdge, GraphNode, SourceGraphSummary
from abicheck.buildsource.source_link import link_source_abi
from abicheck.model.declared_name import declared_name
from abicheck.model.graph_entity_identity import (
    UnresolvedOccurrences,
    type_identity,
    unresolved_evidence,
    unresolved_identity,
)

# ── the declared name ──────────────────────────────────────────────────────

#: Symbols g++/clang++ emit, with the name a demangler prints before "(".
_SYMBOLS = {
    "_ZL1hi": "h",
    "_ZL1hl": "h",
    "_ZL1hP1Q": "h",
    "__ZL1hi": "h",
    "_Z1hi": "h",
    "_ZN1aL1hEi": "a::h",
    "_ZN1a1b1hEPKc": "a::b::h",
    "_ZNK1C1hEv": "C::h",
    "_ZL1hIiEiT_": "h",
    "_ZL1hIlEiT_": "h",
    "_ZN3BoxIiE3getEv": "Box::get",
    "_ZN5LevelL4LoadEi": "Level::Load",
    "?h@a@@YAHJ@Z": "a::h",
    "plain_c": "plain_c",
    "ns::already": "ns::already",
}


@pytest.mark.parametrize(("symbol", "name"), _SYMBOLS.items())
def test_a_symbol_gives_the_name_it_declares(symbol: str, name: str) -> None:
    assert declared_name(symbol) == name


@pytest.mark.parametrize("symbol", ["_ZZ1fvENKUlvE_clEv", "_ZTv0_n24_N1C1fEv", "_Z"])
def test_a_symbol_that_cannot_be_decoded_gives_no_name(symbol: str) -> None:
    assert declared_name(symbol) is None


# ── name and file, crossed ─────────────────────────────────────────────────


def _graph(root: str, symbol: str, file: str, *others: str) -> SourceGraphSummary:
    helper = f"decl://{symbol}"
    graph = SourceGraphSummary()
    graph.add_node(GraphNode(id="decl://f", kind="source_decl", label="f"))
    graph.add_node(
        GraphNode(
            id=helper,
            kind="source_decl",
            label=symbol,
            attrs={"defined_in_project": True, "def_file": f"{root}/{file}"},
        )
    )
    for other in others:
        path = f"{root}/{other}"
        graph.add_node(GraphNode(id=f"header://{path}", kind="header", label=path))
    graph.add_edge(GraphEdge(src="decl://f", dst=helper, kind="DECL_CALLS_DECL"))
    return graph


def _outcome(old: SourceGraphSummary, new: SourceGraphSummary) -> str:
    (pair,) = reconcile_graph_diff(old, new).reconciled
    return pair.outcome.removeprefix("declaration_")


_OUTCOMES = {
    (False, False): "identity_reconciled_unresolved",
    (True, False): "renamed",
    (False, True): "moved",
    (True, True): "identity_reconciled",
}
_NAMES = [
    ("_ZL1hi", "_ZL1hl", False),
    ("_ZL1hP1Q", "_ZL1hPK1Q", False),
    ("_ZN1aL1hEi", "_ZN1aL1hEiPv", False),
    ("_ZL1hIiEiT_", "_ZL1hIlEiT_", False),
    ("_ZL1hi", "_ZL1gi", True),
    ("_ZL1hi", "_ZL1gl", True),
    ("_ZN1aL1hEi", "_ZN1bL1hEi", True),
]
_FILES = [
    ("a.cpp", "a.cpp", False),
    ("lib/a.cpp", "lib/a.cpp", False),
    ("src/a.cpp", "src/a.cpp", False),
    ("a.cpp", "b.cpp", True),
    ("x/a.cpp", "y/a.cpp", True),
    ("a.cpp", "lib/a.cpp", True),
    ("src/a.cpp", "src/b.cpp", True),
]
#: One checkout, two beside each other, and two below a directory named ``src``.
_ROOTS = [
    ("/work/tree", "/work/tree"),
    ("/work/old", "/work/new"),
    ("/build/a/lib-1.0", "/home/ci/lib"),
    ("/home/me/src/v1", "/home/me/src/v2"),
    ("C:/ci/old", "D:/new"),
]


@pytest.mark.parametrize(
    ("roots", "name", "file"), list(itertools.product(_ROOTS, _NAMES, _FILES))
)
def test_only_the_dimension_that_changed_is_named(
    roots: tuple[str, str], name: tuple[str, str, bool], file: tuple[str, str, bool]
) -> None:
    old = _graph(roots[0], name[0], file[0], "include/api.h")
    new = _graph(roots[1], name[1], file[1], "include/api.h")
    assert _outcome(old, new) == _OUTCOMES[name[2], file[2]]


def test_many_moved_files_do_not_outvote_the_root() -> None:
    """A whole directory moved: its files agree on a root of their own."""
    old = _graph("/o", "_ZL1hi", "x/a.cpp", "x/b.h", "x/c.h", "x/d.h", "include/api.h")
    new = _graph("/n", "_ZL1hl", "y/a.cpp", "y/b.h", "y/c.h", "y/d.h", "include/api.h")
    assert [r.path for r in source_roots(old, new)] == ["/o", "/n"]
    assert _outcome(old, new) == "moved"


def test_a_shared_system_header_is_no_evidence_of_one_checkout() -> None:
    old = _graph("/o", "_ZL1hi", "a.cpp")
    new = _graph("/n", "_ZL1hl", "a.cpp")
    for graph in (old, new):
        for path in ("/usr/include/stdio.h", "/usr/include/math.h"):
            graph.add_node(GraphNode(id=f"header://{path}", kind="header", label=path))
    assert _outcome(old, new) == "identity_reconciled_unresolved"


def test_files_with_nothing_in_common_establish_no_root() -> None:
    old, new = _graph("/o", "_ZL1hi", "a.cpp"), _graph("/n", "_ZL1hl", "b.cpp")
    assert [r.path for r in source_roots(old, new)] == ["", ""]


# ── same-named types seen from two checkouts ───────────────────────────────


@pytest.mark.parametrize(
    "parts", [("Opt",), ("Opt", "/w/api.h", "4:type3:Opt"), ("", "a:b", "#2")]
)
def test_unresolved_evidence_reads_back_what_was_packed(parts: tuple[str, ...]) -> None:
    identity = unresolved_identity("type", *parts)
    assert unresolved_evidence(identity.node_id) == ("type", *parts)
    repeats = UnresolvedOccurrences()
    repeats.allocate(identity)
    second = repeats.allocate(identity).node_id
    assert unresolved_evidence(second) == ("type", *parts, "#2")


def test_a_resolved_identity_has_no_unresolved_evidence() -> None:
    assert unresolved_evidence(type_identity("ns::Opt").node_id) == ()


def _opts(root: str, *bits: int, header: str = "api.h") -> SourceGraphSummary:
    graph = SourceGraphSummary()
    path = f"{root}/{header}"
    for scope, size in enumerate(bits):
        node = unresolved_identity("type", "Opt", path, f"scope{scope}").node_id
        graph.add_node(
            GraphNode(
                id=node,
                kind="record_type",
                label="Opt",
                attrs={"size_bits": size, "def_file": path},
            )
        )
    return graph


def test_each_of_two_same_named_types_is_matched_to_itself() -> None:
    result = reconcile_graph_diff(_opts("/o", 32, 64), _opts("/n", 32, 64))
    assert {p.outcome for p in result.reconciled} == {"declaration_identity_unchanged"}
    assert [
        (p.old_node.attrs["size_bits"], p.new_node.attrs["size_bits"])
        for p in result.reconciled
    ] in ([(32, 32), (64, 64)], [(64, 64), (32, 32)])


def test_a_same_named_type_whose_layout_changed_is_not_called_unchanged() -> None:
    result = reconcile_graph_diff(_opts("/o", 32, 64), _opts("/n", 32, 128))
    assert [p.old_node.attrs["size_bits"] for p in result.reconciled] == [32]


# ── two declarations under one L4 identity ─────────────────────────────────


def _function(file: str, body: str, mangled: str = "_ZL5clampi") -> SourceEntity:
    if file.startswith("/"):  # absolute on a host with drive letters too
        file = Path.cwd().anchor + file[1:]
    placed = internal_declaration(file, body)
    return SourceEntity(
        id="e",
        kind="function",
        qualified_name="clamp",
        mangled_name=mangled,
        signature_hash="s",
        names={INTERNAL_DECLARATION: placed} if placed else {},
        visibility="public_header",
    )


def _link(*entities: SourceEntity) -> tuple[int, int]:
    surface = link_source_abi([SourceAbiTu(functions=[e]) for e in entities])
    return len(surface.identity_collisions), len(surface.reachable_declarations)


@pytest.mark.parametrize(
    ("entities", "collisions"),
    [
        ([("/p/one.h", "a"), ("/p/two.h", "b")], 1),
        ([("/p/one.h", "a"), ("/p/two.h", "b"), ("/p/three.h", "c")], 2),
        ([("/p/one.h", "a"), ("/p/two.h", "b")] * 5, 1),
        # One header reached by many sources, and through "..".
        ([("/p/one.h", "a")] * 5, 0),
        ([("/p/one.h", "a"), ("/p/x/../one.h", "a")], 0),
        # One header whose macros expand to another body in another source.
        ([("/p/one.h", "a"), ("/p/one.h", "b")], 0),
        # An installed copy of the header.
        ([("/p/one.h", "a"), ("/install/one.h", "a")], 0),
        # A forward declaration beside the definition, and an unknown location.
        ([("/p/one.h", ""), ("/p/two.h", "b")], 0),
        ([("one.h", "a"), ("two.h", "b")], 0),
    ],
)
def test_only_proven_different_declarations_collide(
    entities: list[tuple[str, str]], collisions: int
) -> None:
    built = [_function(file, body) for file, body in entities]
    assert _link(*built) == (collisions, collisions + 1)
    assert _link(*reversed(built)) == (collisions, collisions + 1)


def test_a_collision_names_both_files() -> None:
    entities = _function("/p/include/one.h", "a"), _function("/p/include/two.h", "b")
    surface = link_source_abi([SourceAbiTu(functions=list(entities))])
    assert surface.identity_collisions == [
        {
            "identity": "_ZL5clampi",
            "qualified_name": "clamp",
            "file_a": "include/one.h",
            "file_b": "include/two.h",
        }
    ]
