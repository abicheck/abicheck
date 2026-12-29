# Copyright 2026 Nikolay Petrov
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

"""Indexed query layer over an :class:`~abicheck.model.AbiSnapshot` (ADR-025 D0).

The snapshot is, in effect, a *typed declaration graph*: functions reference
parameter/return types, records reference field/base/typedef types, every
declaration carries header provenance and visibility. The rest of the codebase
queries that graph one edge at a time (``surface.py`` walks the reachability
closure; ``compare/internal_leak.py`` walks public→private). :class:`SurfaceGraph` is
the shared, read-only, *order-stable* index those one-edge call sites lack — it
owns no detection logic, only structure.

It is the substrate for the API-surface-intelligence capabilities in ADR-025:
surface metrics (A1), idiom recognition (A2), cross-library reasoning (A3), and
pattern-aware verdicts (A4). Building it is deterministic so every downstream
metric is reproducible and cache-keyable.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .extract.headers.local_linkage import variable_has_local_linkage
from .model import (
    AbiSnapshot,
    Function,
    RecordType,
    ScopeOrigin,
    Variable,
    resolved_fact_value,
)
from .model.aggregate_spelling import member_type_spellings
from .model.comparison_memo import comparison_memoized
from .model.debug_evidence import debug_info_evidence
from .model.evidence_status import EvidenceTier
from .model.execution_cache import request_key
from .model.execution_cache_scoped import ScopedCache
from .model.surface_facts import in_public_surface, is_binary_exported
from .model.type_identifiers import type_identifiers as _type_identifiers

if TYPE_CHECKING:
    from .model.identity import EntityId


def records_by_leaf(snapshot: AbiSnapshot) -> Mapping[str, list[RecordType]]:
    """Every record under the last component of its name, once per comparison."""

    def build() -> dict[str, list[RecordType]]:
        index: dict[str, list[RecordType]] = {}
        for rec in snapshot.declarations.types:
            index.setdefault(rec.name.rsplit("::", 1)[-1], []).append(rec)
        return index

    return comparison_memoized("records_by_leaf", snapshot, build)


@dataclass(frozen=True)
class SurfaceGraph:
    """A read-only indexed view over one :class:`AbiSnapshot`.

    All mappings are built once at construction and are order-stable (sorted),
    so identical snapshots always yield identical graphs.
    """

    snapshot: AbiSnapshot
    # symbol name / mangled name -> Function (public and non-public alike)
    functions_by_name: Mapping[str, Function]
    # record name (and trailing ``::`` segment) -> RecordType
    types_by_name: Mapping[str, RecordType]
    # type name -> set of type names it references (fields, bases, typedef target)
    type_refs: Mapping[str, frozenset[str]]
    # header path -> declaration names defined there
    by_header: Mapping[str, frozenset[str]]
    # public root symbol -> the type names its signature directly references
    _root_seed_types: Mapping[str, frozenset[str]] = field(default_factory=dict)

    def public_roots(self) -> frozenset[str]:
        """Names of the declarations ``_root_seed_types`` was built from --
        ``Visibility.PUBLIC`` functions/variables by default, or, when this
        graph was built with a resolved ``public_entity_ids`` set (ADR-063
        Phase 3 D5), exactly the declarations whose own ``EntityId`` is a
        member of that set instead. The filtering happens once, per
        declaration, in :func:`_build_root_seed_types` itself -- **not**
        here as a post-hoc name-level narrowing: a narrowing pass over
        already-unioned per-name seed types cannot un-union a specific
        excluded overload's own seeds back out of a name two-or-more
        overloads share, which is exactly the bug a review round caught
        (Codex/CodeRabbit, PR #962) in an earlier version of this design
        that filtered here instead of at seed-collection time.
        """
        return frozenset(self._root_seed_types)

    def reachable_types(self, root: str) -> frozenset[str]:
        """Known types transitively reachable from public *root*'s signature."""
        seeds = self._root_seed_types.get(root)
        if not seeds:
            return frozenset()
        seen: set[str] = set()
        queue = list(seeds)
        while queue:
            name = queue.pop()
            if name in seen:
                continue
            seen.add(name)
            # Canonicalise an unqualified name (``A``) to the record's full key
            # (``ns::A``) before following its adjacency, so ``type_refs`` can
            # stay keyed only by the full name (no duplicated alias entries that
            # would inflate fan-in).
            rec = self.types_by_name.get(name)
            key = rec.name if rec is not None else name
            for ref in self.type_refs.get(key, frozenset()):
                if ref not in seen:
                    queue.append(ref)
        return frozenset(n for n in seen if n in self.types_by_name)

    def _aliases(self, type_name: str) -> frozenset[str]:
        """All names a reference may use for *type_name*: full + trailing segment.

        A field written ``A`` inside ``ns`` yields the ref ``A``; written
        ``ns::A`` it yields both ``ns::A`` and ``A``. Matching on either form
        keeps fan-in/out consistent with ``reachable_types``'s canonicalisation.
        """
        names = {type_name}
        rec = self.types_by_name.get(type_name)
        full = rec.name if rec is not None else type_name
        names.add(full)
        if "::" in full:
            names.add(full.rsplit("::", 1)[1])
        return frozenset(names)

    def fan_out(self, type_name: str) -> int:
        """Number of distinct types *type_name* directly references."""
        rec = self.types_by_name.get(type_name)
        key = rec.name if rec is not None else type_name
        return len(self.type_refs.get(key, frozenset()))

    def fan_in(self, type_name: str) -> int:
        """Number of distinct types that directly reference *type_name*."""
        aliases = self._aliases(type_name)
        count = 0
        for refs in self.type_refs.values():
            if aliases & refs:
                count += 1
        return count


def _build_functions_by_name(snap: AbiSnapshot) -> dict[str, Function]:
    """Index all functions by both demangled and mangled name."""
    functions_by_name: dict[str, Function] = {}
    for fn in snap.declarations.functions:
        for key in (fn.name, fn.mangled):
            functions_by_name.setdefault(key, fn)
    return functions_by_name


def _build_types_by_name(snap: AbiSnapshot) -> dict[str, RecordType]:
    """Index records by full name and by trailing ``::`` segment."""
    types_by_name: dict[str, RecordType] = {}
    for rec in snap.declarations.types:
        types_by_name.setdefault(rec.name, rec)
        if "::" in rec.name:
            types_by_name.setdefault(rec.name.rsplit("::", 1)[1], rec)
    return types_by_name


def _build_type_refs(snap: AbiSnapshot) -> dict[str, frozenset[str]]:
    """Build the adjacency map: type name -> types it directly references.

    A record references the types named in its fields and bases; a typedef
    references the types named in its target.  Keyed only by the canonical
    full name so ``reachable_types()`` / cohesion resolution via
    ``types_by_name`` avoids duplicate alias entries that would inflate fan-in.
    """
    type_refs: dict[str, frozenset[str]] = {}
    for rec in snap.declarations.types:
        refs: set[str] = set()
        for spelling in member_type_spellings(rec):
            refs |= _type_identifiers(spelling)
        bases = resolved_fact_value(rec.bases_fact, [])
        virtual_bases = resolved_fact_value(rec.virtual_bases_fact, [])
        for base in bases:
            refs |= _type_identifiers(base)
        for base in virtual_bases:
            refs |= _type_identifiers(base)
        type_refs[rec.name] = frozenset(refs)
    for alias, target in snap.declarations.typedefs.items():
        type_refs.setdefault(alias, frozenset(_type_identifiers(target)))
    return type_refs


def _build_root_seed_types(
    snap: AbiSnapshot, *, public_entity_ids: frozenset[EntityId] | None = None
) -> dict[str, frozenset[str]]:
    """Map each public root symbol to the type names its signature touches.

    C++ overloads share a demangled name but reference different types; their
    seed sets are unioned so no overload's types are lost by overwrite --
    but each overload's own seeds are only unioned in when *that overload
    itself* passes :func:`_is_public` (``public_entity_ids`` membership when
    given, else the legacy ``Visibility.PUBLIC`` check). Filtering per
    declaration here, before the union, is what keeps a name-level narrowing
    pass unnecessary and correct: unioning first and narrowing by name
    afterward (an earlier version of this design) could not un-union one
    excluded overload's seeds back out of a name a still-included sibling
    overload shares — a resolved-entity-id exclusion for `f(double)` leaked
    its referenced types into `f`'s reachable set whenever `f(int)` stayed
    included (Codex/CodeRabbit review, PR #962).
    """
    root_seed_types: dict[str, frozenset[str]] = {}
    for fn in snap.declarations.functions:
        if not _is_public(fn, public_entity_ids):
            continue
        seeds = set(_type_identifiers(fn.return_type))
        for p in fn.params:
            seeds |= _type_identifiers(getattr(p, "type", None))
        root_seed_types[fn.name] = root_seed_types.get(
            fn.name, frozenset()
        ) | frozenset(seeds)
    for var in snap.declarations.variables:
        if not _is_public(var, public_entity_ids):
            continue
        root_seed_types[var.name] = root_seed_types.get(
            var.name, frozenset()
        ) | frozenset(_type_identifiers(var.type))
    return root_seed_types


def _build_by_header(snap: AbiSnapshot) -> dict[str, set[str]]:
    """Map each source header to the declaration names defined there."""
    by_header: dict[str, set[str]] = {}
    for fn in snap.declarations.functions:
        if fn.source_header:
            by_header.setdefault(fn.source_header, set()).add(fn.name)
    for var in snap.declarations.variables:
        if var.source_header:
            by_header.setdefault(var.source_header, set()).add(var.name)
    for rec in snap.declarations.types:
        if rec.source_header:
            by_header.setdefault(rec.source_header, set()).add(rec.name)
    for en in snap.declarations.enums:
        if en.source_header:
            by_header.setdefault(en.source_header, set()).add(en.name)
    return by_header


_GRAPHS = ScopedCache("abicheck.surface_graph.shared")


@contextmanager
def shared_surface_graphs() -> Iterator[None]:
    """Share one :class:`SurfaceGraph` per (snapshot, public-id set) between
    the consumers that run inside this scope.

    ``compare()`` runs two opt-in stages that each build a graph per side
    -- ``--surface-metrics`` (:func:`compute_surface_metrics`) and
    ``--pattern-verdicts`` (``pattern_verdicts.apply_pattern_verdicts``) --
    over the same snapshots with the same resolved public-id sets, so with
    both enabled every graph was built twice. A per-comparison memo was the
    wrong owner: it would keep the graphs resident for the whole comparison
    even when only one stage asks (the comparison memo's own docstring
    records the ~5 MiB that cost on the memory gate). ``compare()`` instead
    opens this scope around exactly those two stages, so the graphs live
    from the first stage's build to the end of the second and no longer.

    Outside a scope :func:`build_surface_graph` builds afresh, exactly as
    before. A graph is a frozen, read-only view, and the snapshots are
    read-only while ``compare()`` runs, so sharing one cannot change what
    either stage observes.
    """
    with _GRAPHS.scope():
        yield


def build_surface_graph(
    snap: AbiSnapshot, *, public_entity_ids: frozenset[EntityId] | None = None
) -> SurfaceGraph:
    """Construct the deterministic :class:`SurfaceGraph` for *snap*.

    *public_entity_ids* (ADR-063 Phase 3 D5) narrows :meth:`SurfaceGraph.
    public_roots` to declarations resolved as public by
    ``policy.public_surface_query.PublicSurfaceQuery`` for *this side* of a real
    two-snapshot comparison, instead of re-deriving ``Visibility.PUBLIC``
    from *snap* alone. ``None`` (every call site outside ``compare()``'s
    own pipeline) preserves the exact pre-Phase-3 behavior.

    Inside :func:`shared_surface_graphs` the graph for the same *snap*
    object and the same public-id set (compared by value) is built once.
    """
    return _GRAPHS.get_or_compute(
        request_key(snapshot=id(snap), public_entity_ids=public_entity_ids),
        lambda: _build_surface_graph(snap, public_entity_ids=public_entity_ids),
        pin=snap,
    )


def _build_surface_graph(
    snap: AbiSnapshot, *, public_entity_ids: frozenset[EntityId] | None
) -> SurfaceGraph:
    functions_by_name = _build_functions_by_name(snap)
    types_by_name = _build_types_by_name(snap)
    type_refs = _build_type_refs(snap)
    root_seed_types = _build_root_seed_types(snap, public_entity_ids=public_entity_ids)
    by_header = _build_by_header(snap)

    graph = SurfaceGraph(
        snapshot=snap,
        functions_by_name=dict(sorted(functions_by_name.items())),
        types_by_name=dict(sorted(types_by_name.items())),
        type_refs=dict(sorted(type_refs.items())),
        by_header={k: frozenset(v) for k, v in sorted(by_header.items())},
        _root_seed_types=dict(sorted(root_seed_types.items())),
    )
    return graph


# --------------------------------------------------------------------------- #
# A1 — surface structure & metrics (ADR-025 D1.1)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class HeaderCoverage:
    """Per-header declared-vs-exported coverage."""

    header: str
    declared: int  # declarations physically defined in this header
    exported: int  # of those, ones that resolve to an exported symbol
    cohesion_clusters: int  # connected components of the declared type graph


@dataclass(frozen=True)
class SurfaceMetrics:
    """Structural facts about one snapshot's public surface (ADR-025 A1).

    Descriptive only — these never drive a verdict on their own.
    """

    library: str
    version: str
    evidence_tier: str
    public_functions: int
    public_variables: int
    public_types: int
    public_enums: int
    exported_symbols: int
    undocumented_exports: int  # exported symbols with EXPORT_ONLY origin
    undocumented_export_ratio: float
    top_fan_in: list[tuple[str, int]]  # (type_name, fan_in), highest first
    header_coverage: list[HeaderCoverage]

    def to_dict(self) -> dict[str, object]:
        return {
            "library": self.library,
            "version": self.version,
            "evidence_tier": self.evidence_tier,
            "public_functions": self.public_functions,
            "public_variables": self.public_variables,
            "public_types": self.public_types,
            "public_enums": self.public_enums,
            "exported_symbols": self.exported_symbols,
            "undocumented_exports": self.undocumented_exports,
            "undocumented_export_ratio": round(self.undocumented_export_ratio, 4),
            "top_fan_in": [{"type": n, "fan_in": c} for n, c in self.top_fan_in],
            "header_coverage": [
                {
                    "header": h.header,
                    "declared": h.declared,
                    "exported": h.exported,
                    "cohesion_clusters": h.cohesion_clusters,
                }
                for h in self.header_coverage
            ],
        }


def _evidence_tier(snap: AbiSnapshot) -> str:
    if snap.from_headers:
        return EvidenceTier.HEADER_AWARE.value
    # `is not None` would make ELF_ONLY unreachable on the normal dump path,
    # which always attaches a (possibly empty) metadata object.
    if debug_info_evidence(snap).basic:
        return EvidenceTier.DWARF_AWARE.value
    return EvidenceTier.ELF_ONLY.value


def _public_type_counts(
    snap: AbiSnapshot,
    *,
    public_entity_ids: frozenset[EntityId] | None = None,
    public_type_names: frozenset[str] | None = None,
) -> tuple[int, int]:
    """Count public record types and enums.

    When *public_entity_ids* is given (ADR-063 Phase 3 D5), counts
    directly from it — the caller already resolved this once
    (``compute_surface_metrics``'s own two-snapshot caller), so a second,
    independent resolution here would be exactly the redundant
    recomputation this phase's design elsewhere avoids. Otherwise (every
    call site outside ``compare()``'s own pipeline, ``None``'s the only
    case reachable): ``snap.types``/``snap.enums`` is the *full parsed
    universe* — when headers are scoped it includes private and
    transitively-included declarations, so raw ``len()`` would inflate the
    public-surface counts (ADR-025 A1). Reuse the ADR-024 public-surface
    resolver: when it cannot resolve a surface (no header-derived
    visibility, e.g. ELF-only), fall back to the raw counts, which are then
    correct because nothing was scoped.

    That resolution is the caller's (*public_type_names*, the resolved
    public type closure, ``None`` when unresolvable): this module is a leaf
    the ``policy/`` layer calls into, never the reverse
    (``PublicSurfaceQuery.public_type_names``).
    """
    if public_entity_ids is not None:
        public_records = sum(
            1
            for r in snap.declarations.types
            if r.entity_id is not None and r.entity_id in public_entity_ids
        )
        public_enums = sum(
            1
            for e in snap.declarations.enums
            if e.entity_id is not None and e.entity_id in public_entity_ids
        )
        return public_records, public_enums

    if public_type_names is None:
        return len(snap.declarations.types), len(snap.declarations.enums)

    def _in_surface(name: str) -> bool:
        # A public signature may name a namespaced record unqualified (``A`` for
        # ``ns::A``), so the closure can hold only the short spelling. Count the
        # record if *either* its canonical name or its trailing segment is in
        # the public surface.
        if name in public_type_names:
            return True
        return "::" in name and name.rsplit("::", 1)[1] in public_type_names

    public_records = sum(1 for r in snap.declarations.types if _in_surface(r.name))
    public_enums = sum(1 for e in snap.declarations.enums if _in_surface(e.name))
    return public_records, public_enums


def _header_cohesion_clusters(graph: SurfaceGraph, decls: frozenset[str]) -> int:
    """Connected components of the type-reference graph restricted to *decls*.

    A header that is really N unrelated modules shows N clusters; a cohesive
    header shows 1. Only the type declarations in the header participate.
    """
    nodes = {d for d in decls if d in graph.types_by_name}
    if not nodes:
        return 0
    parent: dict[str, str] = {n: n for n in nodes}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for n in nodes:
        for ref in graph.type_refs.get(n, frozenset()):
            # A reference may use the unqualified spelling (``A`` for ``ns::A``);
            # canonicalise it through types_by_name to the record's full name
            # before testing membership, so a single ``ns::B -> ns::A`` component
            # is not split into two clusters (ADR-027 review).
            rec = graph.types_by_name.get(ref)
            canonical = rec.name if rec is not None else ref
            if canonical in nodes:
                union(n, canonical)
    return len({find(n) for n in nodes})


def _is_public(
    decl: Function | Variable, public_entity_ids: frozenset[EntityId] | None
) -> bool:
    """Whether *decl* counts as public for this function's *public-only*
    tallies — ``public_entity_ids`` membership when given (ADR-063 Phase 3
    D5), else the pre-Phase-3 ``Visibility.PUBLIC`` check, unchanged."""
    if public_entity_ids is None:
        return in_public_surface(decl)
    return decl.entity_id is not None and decl.entity_id in public_entity_ids


def _is_exported(
    decl: Function | Variable, public_entity_ids: frozenset[EntityId] | None
) -> bool:
    """Whether *decl* counts toward this function's *export*-named tallies
    (``exported_symbols``, ``undocumented_export_ratio``, the per-header
    ``exported`` column).

    Public membership *and* a confirmed binary export, which is what those
    counters have always measured: before the three surface facts were split
    (``model/surface_facts.py``), ``Visibility.PUBLIC`` meant both at once, so
    one predicate served both and the counters' name stayed true by accident.
    With the facts separated, a promised-but-unexported declaration (a public
    inline function, or one a version script stopped exporting) passes the
    public test and must still not be counted as a binary export, or the
    export-coverage and undocumented-export metrics silently describe
    something else (Codex review, P2).

    Deliberately the conjunction rather than the export fact alone: an
    export-table-only entry is excluded here exactly as it was before, since
    these are *public*-surface metrics; this keeps every pre-split snapshot's
    numbers identical (a legacy ``PUBLIC`` record's derived export fact is
    true, ``ELF_ONLY`` fails the public half, ``HIDDEN`` fails both).
    """
    return _is_public(decl, public_entity_ids) and is_binary_exported(decl)


def _top_fan_in(
    graph: SurfaceGraph, names: list[str], top_n: int
) -> list[tuple[str, int]]:
    """Build one inverse index for a metrics batch, then discard it.

    Source ordinals deduplicate references matching both full and short
    spellings. Nothing is retained on the snapshot or shared graph.
    """
    incoming: dict[str, set[int]] = {}
    for source, refs in enumerate(graph.type_refs.values()):
        for ref in refs:
            incoming.setdefault(ref, set()).add(source)
    counts: list[tuple[str, int]] = []
    for name in names:
        sources = [incoming.get(alias, set()) for alias in graph._aliases(name)]
        if len(sources) == 1:
            count = len(sources[0])
        elif len(sources) == 2:
            left, right = sources
            # Intersect instead of copying a large shared short-name bucket
            # for every qualified type using that alias.
            count = len(left) + len(right) - len(left & right)
        else:
            count = len(set().union(*sources))
        counts.append((name, count))
    counts.sort(key=lambda pair: (-pair[1], pair[0]))
    return [(name, count) for name, count in counts[:top_n] if count > 0]


def _undocumented_exports(
    snap: AbiSnapshot,
    public_entity_ids: frozenset[EntityId] | None,
    exported_symbols: int,
) -> tuple[int, int]:
    """(undocumented exports, the export count the ratio is taken over).

    An undocumented export is a binary export no public header declares. A
    header dump makes no declaration for it -- castxml and clang parse only
    what the headers declare -- so it exists only in the export table, and
    counting it from the declaration list finds none: the metric was
    structurally zero on every real header-backed snapshot, and
    ``undocumented_export_ratio_increased`` could never be reported. When the
    snapshot has an export table and header provenance, the table is
    accounted the way ``exported_not_public`` accounts it
    (``buildsource.export_account_decision``: a public declaration, a C++
    compiler artifact, an allocator interposer or a public template
    instantiation is documented), over every export. Otherwise (no table, no
    header provenance: a hand-built or binary-only snapshot) the legacy
    declaration count applies -- ``EXPORT_ONLY`` declarations over the
    exported public ones.
    """
    from .buildsource.export_resolution import undocumented_exports
    from .compare.export_names import default_export_names

    decls: list[Function | Variable] = [
        *snap.declarations.functions,
        *snap.declarations.variables,
    ]
    exported = default_export_names(snap) if snap.from_headers else None
    if exported is not None and any(
        d.origin == ScopeOrigin.PUBLIC_HEADER for d in decls
    ):
        return undocumented_exports(snap, frozenset(exported)), len(exported)
    legacy = len(
        {
            d.mangled
            for d in decls
            if _is_exported(d, public_entity_ids)
            and d.origin == ScopeOrigin.EXPORT_ONLY
        }
    )
    return legacy, exported_symbols


def compute_surface_metrics(
    snap: AbiSnapshot,
    *,
    top_n: int = 10,
    public_entity_ids: frozenset[EntityId] | None = None,
    public_type_names: frozenset[str] | None = None,
) -> SurfaceMetrics:
    """Compute the A1 descriptive metrics for *snap*.

    *public_entity_ids* (ADR-063 Phase 3 D5): when given, every *public-only*
    tally below (``public_functions``/``public_variables``/
    ``exported_symbols``/``undocumented_export_ratio``/``exported_counts``/
    ``public_types``/``public_enums``) counts a declaration as public when
    its own resolved ``EntityId`` is a member, instead of re-deriving
    ``Visibility.PUBLIC`` from *snap* alone -- matching
    ``build_surface_graph``'s identical parameter. ``declared_counts``
    stays unfiltered in every case, ``None`` or not: it counts declarations
    physically defined in a header regardless of visibility, and
    ``exported_counts`` is measured *against* it as a denominator, so
    filtering it too would misreport header coverage rather than fix it.

    *public_type_names*: the resolved public type closure used for
    ``public_types``/``public_enums`` when *public_entity_ids* is ``None``;
    ``None`` means the surface was not resolvable and raw counts apply
    (``PublicSurfaceQuery.public_type_names`` resolves it).
    """
    graph = build_surface_graph(snap, public_entity_ids=public_entity_ids)

    # A redeclaration adds an occurrence, while the symbol keeps its identity.
    functions, variables = snap.declarations.functions, snap.declarations.variables
    public_functions = len(
        {f.mangled for f in functions if _is_public(f, public_entity_ids)}
    )
    public_variables = len(
        {
            # TU merging has already coalesced local redeclarations, but
            # the remaining declarations can share an EntityId across TUs.
            id(v) if variable_has_local_linkage(v) else v.entity_id or v.mangled
            for v in variables
            if _is_public(v, public_entity_ids)
        }
    )
    # Iterate canonical record names (each real record once, by full name) so a
    # namespaced record is not listed twice under both ``ns::A`` and ``A``.
    canonical_type_names = sorted({rec.name for rec in snap.declarations.types})
    top_fan_in = _top_fan_in(graph, canonical_type_names, top_n)

    # Count declaration occurrences and distinct exported symbols per header.
    declared_counts: dict[str, int] = {}
    exports_by_header: dict[str, set[str]] = {}
    exported_names: set[str] = set()

    def _bump(table: dict[str, int], header: str | None) -> None:
        if header:
            table[header] = table.get(header, 0) + 1

    symbol_groups: tuple[Sequence[Function | Variable], ...] = (functions, variables)
    for group in symbol_groups:
        for decl in group:
            header = decl.source_header
            _bump(declared_counts, header)
            if _is_exported(decl, public_entity_ids):
                exported_names.add(decl.mangled)
                if header:
                    exports_by_header.setdefault(header, set()).add(decl.mangled)
    for rec in snap.declarations.types:
        _bump(declared_counts, rec.source_header)
    for en in snap.declarations.enums:
        _bump(declared_counts, en.source_header)

    exported_symbols = len(exported_names)
    undocumented, export_total = _undocumented_exports(
        snap, public_entity_ids, exported_symbols
    )
    ratio = (undocumented / export_total) if export_total else 0.0

    coverage: list[HeaderCoverage] = []
    for header in sorted(declared_counts):
        coverage.append(
            HeaderCoverage(
                header=header,
                declared=declared_counts[header],
                exported=len(exports_by_header.get(header) or ()),
                # Cohesion is over the *type* declarations in the header, which
                # do not overload, so the by_header name set is exact here.
                cohesion_clusters=_header_cohesion_clusters(
                    graph, graph.by_header.get(header, frozenset())
                ),
            )
        )

    public_types, public_enums = _public_type_counts(
        snap,
        public_entity_ids=public_entity_ids,
        public_type_names=public_type_names,
    )

    return SurfaceMetrics(
        library=snap.library,
        version=snap.version,
        evidence_tier=_evidence_tier(snap),
        public_functions=public_functions,
        public_variables=public_variables,
        public_types=public_types,
        public_enums=public_enums,
        exported_symbols=exported_symbols,
        undocumented_exports=undocumented,
        undocumented_export_ratio=ratio,
        top_fan_in=top_fan_in,
        header_coverage=coverage,
    )


def unresolved_export_ratio(
    snap: AbiSnapshot, surfaces: object | None = None
) -> float | None:
    """The share of *snap*'s exports its parsed public headers do not let
    the contract place (``buildsource.export_resolution``), or ``None``
    without an export table or header provenance. *surfaces* is the
    comparison's ``ComparisonPublicSurfaces`` (anything else resolves anew)."""
    from .buildsource.export_resolution import contract_export_resolution

    resolution = contract_export_resolution(snap, surfaces)
    return None if resolution is None else resolution.unresolved_ratio
