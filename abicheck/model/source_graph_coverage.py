# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors

"""Per-pass coverage of the L5 source graph, as I4 coverage records
(evidence-entity-model plan, Phase 4).

``SourceGraphSummary`` records, per extractor pass, whether it ran over the
whole project (``extractor_passes``), over a narrowed set of compile units
(``narrowed_passes`` + ``narrowed_scope``), or hit per-TU diagnostics
(``degraded_passes``) -- see ``docs/learn/graph-coverage.md``. This module
is the one owner of how those flags translate into "which edge kinds does
this pass vouch for, over which scope":

- :data:`PASS_EDGE_KINDS` -- the edge-kind family each pass produces;
- :data:`HEADER_PASS_ALIAS` -- each build-integrated pass's header-only
  counterpart (``buildsource/header_graph*.py``), the same family from a
  different producer;
- :data:`HEADER_FULL_VISIBILITY_KINDS` -- the kinds a header-only pass sees
  project-wide. A call or reference inside an out-of-line body is invisible
  to it, so for those kinds its run covers only header-written bodies.

:func:`pass_coverage_records` turns one graph's flags into
:class:`~abicheck.model.edge_coverage.CoverageRecord` rows for one edge kind.
Scope units are compile-unit / file paths, with
:data:`~abicheck.model.edge_coverage.ALL_UNITS` for a whole-project pass.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Protocol, TypeVar, cast

from .edge_coverage import ALL_UNITS, CoverageRecord, ProducerRun
from .graph_vocabulary import (
    CALLBACK_EDGE_KINDS,
    TEMPLATE_EDGE_KINDS,
    TEMPLATE_NODE_KINDS,
    VIRTUAL_DISPATCH_EDGE_KINDS,
    VIRTUAL_DISPATCH_NODE_KINDS,
)

_G = TypeVar("_G")


class SourceGraphSummary(Protocol):
    """The pass-flag fields of ``model.source_graph.SourceGraphSummary`` this
    module reads -- a protocol, since ``source_graph`` imports this module."""

    extractor_passes: dict[str, bool]
    narrowed_passes: dict[str, bool]
    narrowed_scope: dict[str, frozenset[str]]
    degraded_passes: dict[str, bool]


__all__ = [
    "BUILD_OPTIONS_PASS",
    "BUILD_TARGETS_PASS",
    "CALL_GRAPH_PASS",
    "HEADER_DECLARATIONS_PASS",
    "SOURCE_ABI_PASS",
    "graph_records_passes",
    "HEADER_BODY_ATTR",
    "HEADER_BODY_HASH_ATTR",
    "HEADER_BODY_RUNS_ATTR",
    "HEADER_HELPER_HASH_ATTR",
    "HEADER_CALL_GRAPH_PASS",
    "HEADER_FULL_VISIBILITY_KINDS",
    "HEADER_INCLUDE_GRAPH_PASS",
    "HEADER_INLINE_BODIES",
    "HEADER_PASS_ALIAS",
    "HEADER_TYPE_GRAPH_PASS",
    "INCLUDE_GRAPH_PASS",
    "L5_EDGE_KINDS",
    "PASS_EDGE_KINDS",
    "ROLE_COVERAGE_MATRIX",
    "TYPE_GRAPH_PASS",
    "SEMANTIC_FAMILIES",
    "SemanticFamily",
    "bodies_seen",
    "body_scoped_closures",
    "family_collected",
    "pass_coverage_records",
    "pass_for_edge_kind",
    "trusted_kinds",
]

CALL_GRAPH_PASS = "call_graph"
#: Evidence-entity-model gap A5: the L4 source-ABI fold, the build-target
#: fold and the build-option linker are producers too, and stamp these flags.
SOURCE_ABI_PASS = "source_abi"
BUILD_TARGETS_PASS = "build_targets"
BUILD_OPTIONS_PASS = "build_options"
HEADER_DECLARATIONS_PASS = "header_declarations"
TYPE_GRAPH_PASS = "type_graph"
INCLUDE_GRAPH_PASS = "include_graph"
HEADER_CALL_GRAPH_PASS = "header_call_graph"
HEADER_TYPE_GRAPH_PASS = "header_type_graph"
HEADER_INCLUDE_GRAPH_PASS = "header_include_graph"
OVERRIDE_GRAPH_PASS = "override_graph"
TEMPLATE_GRAPH_PASS = "template_graph"
CALLBACK_GRAPH_PASS = "callback_graph"
VIRTUAL_DISPATCH_GRAPH_PASS = "virtual_dispatch_graph"
HEADER_OVERRIDE_GRAPH_PASS = "header_override_graph"
HEADER_TEMPLATE_GRAPH_PASS = "header_template_graph"
HEADER_CALLBACK_GRAPH_PASS = "header_callback_graph"
HEADER_VIRTUAL_DISPATCH_GRAPH_PASS = "header_virtual_dispatch_graph"


@dataclass(frozen=True)
class SemanticFamily:
    """One AST-derived semantic fact family (override, virtual dispatch,
    template, callback): the pass flag each producer stamps, and the edges,
    node kinds and provenance the family alone contributes.

    Both producers -- the L5 per-TU pass and the default L2 header pass --
    fold the family through one owner (``buildsource/semantic_fact_folds``),
    so their facts are the same; only the pass flag says which ran. A graph
    carrying neither flag (one stored before the header pass projected these
    facts) never looked for the family: its silence is a coverage gap, not
    an absence (``source_graph_compare.diff_source_graph``)."""

    name: str
    build_pass: str
    header_pass: str
    edge_kinds: frozenset[str]
    node_kinds: frozenset[str]
    #: The provenance its fold stamps on what it mints.
    provenance: str


SEMANTIC_FAMILIES: tuple[SemanticFamily, ...] = (
    SemanticFamily(
        "override", OVERRIDE_GRAPH_PASS, HEADER_OVERRIDE_GRAPH_PASS,
        frozenset({"METHOD_POSSIBLE_OVERRIDE"}), frozenset(), "override_graph",
    ),
    SemanticFamily(
        "virtual_dispatch", VIRTUAL_DISPATCH_GRAPH_PASS,
        HEADER_VIRTUAL_DISPATCH_GRAPH_PASS, VIRTUAL_DISPATCH_EDGE_KINDS,
        VIRTUAL_DISPATCH_NODE_KINDS, "virtual_dispatch_graph",
    ),
    SemanticFamily(
        "template", TEMPLATE_GRAPH_PASS, HEADER_TEMPLATE_GRAPH_PASS,
        TEMPLATE_EDGE_KINDS, TEMPLATE_NODE_KINDS, "template_graph",
    ),
    SemanticFamily(
        "callback", CALLBACK_GRAPH_PASS, HEADER_CALLBACK_GRAPH_PASS,
        CALLBACK_EDGE_KINDS, frozenset(), "callback_graph",
    ),
)  # fmt: skip


def family_collected(graph: SourceGraphSummary, family: SemanticFamily) -> bool:
    """Whether either producer of *family* left any flag on *graph* (ran in
    full, narrowed, or degraded): the family was looked for."""
    return any(
        name in flags
        for name in (family.build_pass, family.header_pass)
        for flags in (
            graph.extractor_passes,
            graph.narrowed_passes,
            graph.degraded_passes,
        )
    )


#: ADR-046 D3: the roles each role-bearing edge kind can carry, per kind --
#: the vocabulary ``GraphEdge.role`` takes on these kinds. ``type_graph.py``'s
#: ``_walk_types`` emits exactly these role values, each from its own
#: unconditional code path, so a confirmed family-level pass may honestly
#: claim every role below (``inline_graph_fold._mark_role_coverage``); the
#: ADR-038 C.8 clang-plugin producer is a different, filtered walk and is out
#: of scope here. The structural diff's role-change finding reads the same
#: table to tell a usage role from a role-shaped discriminator such as
#: ``CALLBACK_MAY_INVOKE``'s slot id.
ROLE_COVERAGE_MATRIX: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "TYPE_INHERITS": ("base",),
        "TYPE_HAS_FIELD_TYPE": (
            "field",
            "alias",
            "enum_underlying",
            "template_param",
            "default_template_arg",
        ),
        "DECL_HAS_TYPE": (
            "var",
            "return",
            "param",
            "template_param",
            "default_template_arg",
        ),
        "DECL_REFERENCES_DECL": ("ref",),
    }
)

#: Build-integrated pass -> the edge kinds it produces.
PASS_EDGE_KINDS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        CALL_GRAPH_PASS: frozenset({"DECL_CALLS_DECL"}),
        TYPE_GRAPH_PASS: frozenset(
            {
                "DECL_REFERENCES_DECL",
                "DECL_HAS_TYPE",
                "TYPE_HAS_FIELD_TYPE",
                "TYPE_INHERITS",
            }
        ),
        INCLUDE_GRAPH_PASS: frozenset({"COMPILE_UNIT_INCLUDES_FILE"}),
        SOURCE_ABI_PASS: frozenset({"SOURCE_DECLARES", "SOURCE_DECL_MAPS_TO_SYMBOL"}),
        BUILD_TARGETS_PASS: frozenset(
            {"TARGET_HAS_PUBLIC_HEADER", "TARGET_DEPENDS_ON"}
        ),
        BUILD_OPTIONS_PASS: frozenset({"BUILD_OPTION_AFFECTS_SYMBOL"}),
    }
)

#: Build-integrated pass -> its header-only counterpart.
HEADER_PASS_ALIAS: Mapping[str, str] = MappingProxyType(
    {
        CALL_GRAPH_PASS: HEADER_CALL_GRAPH_PASS,
        TYPE_GRAPH_PASS: HEADER_TYPE_GRAPH_PASS,
        INCLUDE_GRAPH_PASS: HEADER_INCLUDE_GRAPH_PASS,
        SOURCE_ABI_PASS: HEADER_DECLARATIONS_PASS,
    }
)

#: Kinds a header-only pass has project-wide visibility of: declaration-level
#: facts (a base class, a field type, a parameter type) and file inclusion.
#: ``DECL_CALLS_DECL``/``DECL_REFERENCES_DECL`` need a function body, which a
#: header-only pass sees only when it is written in a header.
HEADER_FULL_VISIBILITY_KINDS: frozenset[str] = frozenset(
    {
        "DECL_HAS_TYPE",
        "TYPE_HAS_FIELD_TYPE",
        "TYPE_INHERITS",
        "COMPILE_UNIT_INCLUDES_FILE",
        # Every declaration a parsed header makes is visible to a header pass.
        "SOURCE_DECLARES",
    }
)

#: The one unit a header-only pass covers for a body-dependent kind.
HEADER_INLINE_BODIES = "header_inline_bodies"

#: The ``source_decl`` node attribute a header-only pass sets on each
#: declaration whose body it parsed in full -- per-declaration body coverage
#: (ADR-077 D5). Read through :func:`bodies_seen`.
HEADER_BODY_ATTR = "header_body"

#: The fingerprint of such a body, ``"<as written>:<as compiled>"``. Absent for
#: a body the pass does not compare. A node several functions share has
#: :func:`joined_header_bodies`. Read through :func:`same_header_body`.
HEADER_BODY_HASH_ATTR = "header_body_hash"

#: The same for the body of a template or an instantiation, which is compared
#: only as a part of a public body that calls it.
HEADER_HELPER_HASH_ATTR = "header_helper_body_hash"

#: The constructors and destructors a body runs, as :func:`joined_header_bodies`.
#: No edge leads to them, and one of a private class may have no node.
HEADER_BODY_RUNS_ATTR = "header_body_runs"

L5_EDGE_KINDS: frozenset[str] = frozenset().union(*PASS_EDGE_KINDS.values())

#: The kinds a header pass sees only inside a header-written body.
_BODY_KINDS: frozenset[str] = frozenset({"DECL_CALLS_DECL", "DECL_REFERENCES_DECL"})


def joined_header_bodies(bodies: Mapping[str, str]) -> str:
    """One attribute for the bodies of several functions, by linkage name."""
    return " ".join(f"{name}={body}" for name, body in sorted(bodies.items()))


def same_header_body(before: str, after: str) -> bool:
    """Whether two fingerprints are of one body: written or compiled alike. Of
    several bodies, those of the functions both sides have."""
    return not changed_header_bodies(before, after)


def changed_header_bodies(before: str, after: str) -> list[str]:
    """The functions of both sides whose body differs, by linkage name."""
    left, right = _bodies(before), _bodies(after)
    return sorted(
        n
        for n in left.keys() & right.keys()
        if all(a != b for a, b in zip(left[n], right[n], strict=False))
    )


def _bodies(joined: str) -> dict[str, list[str]]:
    found = {}
    for item in joined.split(" "):
        name, _, body = item.rpartition("=")
        found[name] = body.split(":")
    return found


def pass_for_edge_kind(edge_kind: str) -> str | None:
    """The build-integrated pass producing *edge_kind*, or ``None``."""
    for pass_name, kinds in PASS_EDGE_KINDS.items():
        if edge_kind in kinds:
            return pass_name
    return None


def bodies_seen(graph: object, pass_name: str) -> frozenset[str] | None:
    """The ``decl://`` node ids whose body *graph*'s *pass_name* family saw
    in full: ``None`` for a confirmed build-integrated pass (every body), the
    :data:`HEADER_BODY_ATTR`-marked nodes for a clean header-only pass, and
    nothing otherwise -- a narrowed, degraded or absent pass vouches for no
    single body."""
    passes: Mapping[str, bool] = getattr(graph, "extractor_passes", {})
    if passes.get(pass_name, False):
        return None
    header = HEADER_PASS_ALIAS.get(pass_name, "")
    degraded: Mapping[str, bool] = getattr(graph, "degraded_passes", {})
    if not header or not passes.get(header, False) or degraded.get(header, False):
        return frozenset()
    return frozenset(
        n.id
        for n in getattr(graph, "nodes", ())
        if n.attrs.get(HEADER_BODY_ATTR) is True
    )


def body_scoped_closures(
    old: _G, new: _G, common: frozenset[str]
) -> tuple[_G, _G, frozenset[str]]:
    """Admit a body-dependent kind missing from *common* per declaration.

    For each of ``DECL_CALLS_DECL``/``DECL_REFERENCES_DECL`` not already
    trusted on both sides, keep only edges whose source declaration's body
    was seen in full on **both** sides (:func:`bodies_seen`) -- there an
    edge's absence on either side is a verified zero -- and drop that kind's
    other edges from both graphs, so an unseen body is declined (never a
    clean pass, never an invented finding). Returns the narrowed graphs and
    the widened kind set; the inputs unchanged when no body qualifies."""
    keep: dict[str, frozenset[str]] = {}
    for kind in sorted(_BODY_KINDS - common):
        pass_name = pass_for_edge_kind(kind) or ""
        o, n = bodies_seen(old, pass_name), bodies_seen(new, pass_name)
        joint = (n or frozenset()) if o is None else o if n is None else o & n
        if joint:
            keep[kind] = joint
    if not keep:
        return old, new, common
    return _narrow(old, keep), _narrow(new, keep), common | frozenset(keep)


def _narrow(graph: _G, keep: Mapping[str, frozenset[str]]) -> _G:
    edges = getattr(graph, "edges", ())
    kept = [e for e in edges if e.kind not in keep or e.src in keep[e.kind]]
    if len(kept) == len(edges):
        return graph
    return cast(_G, dataclasses.replace(cast(Any, graph), edges=kept))


def trusted_kinds(
    graph: SourceGraphSummary, pass_name: str, family: frozenset[str]
) -> frozenset[str]:
    """Which kinds in *family* a confirmed whole-project *pass_name* vouches
    for on *graph*: nothing when neither pass ran to completion.

    A build-integrated confirmation vouches for the *whole* family -- a real
    per-TU AST replay sees function bodies too, so its "zero" is
    authoritative for every kind. A header-only confirmation vouches only
    for :data:`HEADER_FULL_VISIBILITY_KINDS`, whatever the *other* side of a
    comparison is: a header-only pass's blindness to out-of-line bodies is a
    property of that side alone. This loses a little recall for a
    header-only-vs-header-only comparison's body-dependent kinds, in
    exchange for never tracking the other side's shape -- the simpler,
    strictly-safe rule (``buildsource/source_graph_findings.py``'s pairwise
    comparisons read it)."""
    if graph.extractor_passes.get(pass_name, False):
        return family
    header = HEADER_PASS_ALIAS.get(pass_name, "")
    if header and graph.extractor_passes.get(header, False):
        return family & HEADER_FULL_VISIBILITY_KINDS
    return frozenset()


def _record(
    graph: SourceGraphSummary, pass_name: str, edge_kind: str, *, header: bool
) -> CoverageRecord | None:
    source = f"SourceGraphSummary[{pass_name}]"
    units = frozenset({ALL_UNITS})
    body_blind = header and edge_kind not in HEADER_FULL_VISIBILITY_KINDS
    if graph.degraded_passes.get(pass_name, False):
        return CoverageRecord(
            edge_kind, pass_name, ProducerRun.FAILED, units,
            reason="pass_degraded", source=source,
        )  # fmt: skip
    if graph.extractor_passes.get(pass_name, False):
        if body_blind and edge_kind in _BODY_KINDS:
            return CoverageRecord(
                edge_kind, pass_name, ProducerRun.PARTIAL, units,
                covered=frozenset({HEADER_INLINE_BODIES}),
                reason="header_only_pass_body_blind", source=source,
            )  # fmt: skip
        if body_blind:
            # A header pass never produces this kind at all (a declaration's
            # exported symbol needs the binary / an L4 replay).
            return CoverageRecord(
                edge_kind, pass_name, ProducerRun.PARTIAL, units,
                covered=frozenset(), reason="header_only_pass_cannot_produce",
                source=source,
            )  # fmt: skip
        return CoverageRecord(
            edge_kind, pass_name, ProducerRun.RAN, units, source=source
        )
    if graph.narrowed_passes.get(pass_name, False):
        scope = graph.narrowed_scope.get(pass_name, frozenset())
        return CoverageRecord(
            edge_kind, pass_name, ProducerRun.PARTIAL, units,
            covered=frozenset() if body_blind else frozenset(scope),
            reason="pass_narrowed", source=source,
        )  # fmt: skip
    return None


def pass_coverage_records(
    graph: SourceGraphSummary, edge_kind: str
) -> tuple[CoverageRecord, ...]:
    """Coverage records of the passes that produce *edge_kind* on *graph*:
    the build-integrated pass and its header-only counterpart, each only when
    it left a flag. With neither on record (a hand-built or pre-flag graph),
    one ``not_run`` record -- "unknown whether it ran", never "ran and found
    nothing"."""
    pass_name = pass_for_edge_kind(edge_kind)
    if pass_name is None:
        return ()
    records = [
        rec
        for name, header in (
            (pass_name, False),
            (HEADER_PASS_ALIAS.get(pass_name), True),
        )
        if name and (rec := _record(graph, name, edge_kind, header=header)) is not None
    ]
    if not records:
        records.append(
            CoverageRecord(
                edge_kind,
                pass_name,
                ProducerRun.NOT_RUN,
                frozenset({ALL_UNITS}),
                reason="pass_not_recorded",
                source=f"SourceGraphSummary[{pass_name}]",
            )  # fmt: skip
        )
    return tuple(records)


def graph_records_passes(graph: SourceGraphSummary) -> bool:
    """Whether *graph* recorded any pass flag at all. An unflagged graph (a
    hand-built one, or one stored before its producers stamped coverage)
    cannot say whether a missing edge was looked for: every absence on it is
    ``unknown`` (``compare.edge_query.source_graph_covers``), never the
    legacy "an edge of this kind exists somewhere, so its absence elsewhere
    is real" reading."""
    return bool(
        graph.extractor_passes or graph.narrowed_passes or graph.degraded_passes
    )


def pass_or_legacy_edges(
    graph: object, ran: bool, kinds: tuple[str, ...], legacy: bool
) -> bool:
    """Whether a pass family was collected: its flag, or -- only for a graph
    that records no pass flags at all (gap A5's legacy reading) -- the
    presence of one of its edge *kinds*."""
    return ran or (legacy and any(e.kind in kinds for e in getattr(graph, "edges", ())))
