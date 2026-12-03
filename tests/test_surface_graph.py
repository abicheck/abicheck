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

"""Tests for the SurfaceGraph substrate and A1 metrics (ADR-025)."""

from __future__ import annotations

from abicheck.model import (
    AbiSnapshot,
    EnumType,
    Function,
    Param,
    RecordType,
    ScopeOrigin,
    TypeField,
    Variable,
    Visibility,
)
from abicheck.model.identity import entity_id_for_variable
from abicheck.policy.public_surface_query import PublicSurfaceQuery
from abicheck.surface_graph import (
    build_surface_graph,
    compute_surface_metrics,
)


def _resolved_metrics(snap, **kwargs):
    """``compute_surface_metrics`` with the public type closure resolved the
    way ``diff_surface_metrics`` resolves it (policy owns the resolution)."""
    return compute_surface_metrics(
        snap, public_type_names=PublicSurfaceQuery.public_type_names(snap), **kwargs
    )


def _snap() -> AbiSnapshot:
    # libfoo: open(Handle*) -> Status; Handle embeds Detail; Widget is a god type.
    return AbiSnapshot(
        library="libfoo.so.1",
        version="1.0.0",
        from_headers=True,
        functions=[
            Function(
                name="foo_open",
                mangled="foo_open",
                return_type="Status",
                params=[Param(name="h", type="Handle*", pointer_depth=1)],
                visibility=Visibility.PUBLIC,
                source_header="foo/api.h",
                origin=ScopeOrigin.PUBLIC_HEADER,
            ),
            Function(
                name="foo_internal",
                mangled="_ZL12foo_internalv",
                return_type="void",
                visibility=Visibility.HIDDEN,
                source_header="foo/internal.h",
                origin=ScopeOrigin.PRIVATE_HEADER,
            ),
            Function(
                name="foo_undocumented",
                mangled="foo_undocumented",
                return_type="int",
                visibility=Visibility.PUBLIC,
                origin=ScopeOrigin.EXPORT_ONLY,
            ),
        ],
        variables=[
            Variable(
                name="foo_version",
                mangled="foo_version",
                type="int",
                visibility=Visibility.PUBLIC,
                source_header="foo/api.h",
                origin=ScopeOrigin.PUBLIC_HEADER,
            ),
        ],
        types=[
            RecordType(
                name="Handle",
                kind="struct",
                fields=[TypeField(name="d", type="Detail")],
                source_header="foo/api.h",
                origin=ScopeOrigin.PUBLIC_HEADER,
            ),
            RecordType(
                name="Detail",
                kind="struct",
                fields=[TypeField(name="w", type="Widget")],
                source_header="foo/api.h",
                origin=ScopeOrigin.PUBLIC_HEADER,
            ),
            RecordType(name="Widget", kind="struct", source_header="foo/api.h"),
            # An island type in a different header, referenced by nobody.
            RecordType(name="Island", kind="struct", source_header="foo/extra.h"),
        ],
        enums=[
            EnumType(name="Status", source_header="foo/api.h"),
        ],
    )


def test_graph_is_deterministic() -> None:
    snap = _snap()
    g1 = build_surface_graph(snap)
    g2 = build_surface_graph(snap)
    assert list(g1.types_by_name) == list(g2.types_by_name)
    assert list(g1.type_refs) == sorted(g1.type_refs)
    assert g1.public_roots() == g2.public_roots()
    assert {r: g1.reachable_types(r) for r in g1.public_roots()} == {
        r: g2.reachable_types(r) for r in g2.public_roots()
    }


def test_public_roots_exclude_hidden() -> None:
    g = build_surface_graph(_snap())
    roots = g.public_roots()
    assert "foo_open" in roots
    assert "foo_version" in roots
    assert "foo_internal" not in roots  # HIDDEN


def test_reachable_types_follows_closure() -> None:
    g = build_surface_graph(_snap())
    reached = g.reachable_types("foo_open")
    # foo_open takes Handle*, Handle embeds Detail, Detail embeds Widget.
    assert {"Handle", "Detail", "Widget"} <= reached
    assert "Island" not in reached  # not reachable from any root


def test_fan_in_and_fan_out() -> None:
    g = build_surface_graph(_snap())
    assert g.fan_out("Handle") == 1  # references Detail
    assert g.fan_in("Widget") == 1  # referenced by Detail
    assert g.fan_in("Island") == 0  # referenced by nobody


def test_inverse_reachability_derivable_from_supported_surface() -> None:
    """The inverse relation (type -> roots reaching it) is a *derived* query.

    ``SurfaceGraph`` no longer materialises it eagerly (it had no production
    consumer and cost O(roots x types) to build). The semantic claim it used
    to guard still holds and is asserted here through the supported API:
    ``Widget`` is reached only by ``foo_open``, and ``Island`` by nobody.
    """
    g = build_surface_graph(_snap())
    inverse: dict[str, set[str]] = {}
    for root in g.public_roots():
        for t in g.reachable_types(root):
            inverse.setdefault(t, set()).add(root)
    assert inverse.get("Widget") == {"foo_open"}
    assert "Island" not in inverse


def test_metrics_counts_and_undocumented_ratio() -> None:
    m = _resolved_metrics(_snap())
    assert m.library == "libfoo.so.1"
    assert m.evidence_tier == "header_aware"
    assert m.public_functions == 2  # foo_open + foo_undocumented
    assert m.public_variables == 1
    # Island is parsed but unreachable from any public root, so it is excluded
    # from the public-type count (only Handle/Detail/Widget remain).
    assert m.public_types == 3
    assert m.public_enums == 1
    # 1 EXPORT_ONLY symbol out of 3 exported (2 fns + 1 var).
    assert m.undocumented_exports == 1
    assert abs(m.undocumented_export_ratio - (1 / 3)) < 1e-9


def test_metrics_count_same_named_tu_local_variables_separately() -> None:
    local_id = entity_id_for_variable((), "state", is_extern_c=True)
    global_id = entity_id_for_variable((), "counter", is_extern_c=True)
    locals_ = [
        Variable("state", "state", "int", is_static=True, entity_id=local_id)
        for _ in range(2)
    ]
    globals_ = [
        Variable("counter", "counter", "int", entity_id=global_id) for _ in range(2)
    ]
    snap = AbiSnapshot(library="l", version="1", variables=[*locals_, *globals_])
    assert (
        _resolved_metrics(
            snap, public_entity_ids=frozenset({local_id, global_id})
        ).public_variables
        == 3
    )
    for var in snap.declarations.variables:
        var.entity_id = None
    assert _resolved_metrics(snap).public_variables == 3


def test_overloaded_functions_union_seed_types() -> None:
    # Two C++ overloads share the demangled name "process" but reference
    # different types; both type sets must be reachable from the shared root.
    snap = AbiSnapshot(
        library="l",
        version="1",
        from_headers=True,
        functions=[
            Function(
                name="process",
                mangled="_Z7processP1A",
                return_type="void",
                params=[Param(name="a", type="A*", pointer_depth=1)],
                visibility=Visibility.PUBLIC,
            ),
            Function(
                name="process",
                mangled="_Z7processP1B",
                return_type="void",
                params=[Param(name="b", type="B*", pointer_depth=1)],
                visibility=Visibility.PUBLIC,
            ),
        ],
        types=[
            RecordType(name="A", kind="struct"),
            RecordType(name="B", kind="struct"),
        ],
    )
    g = build_surface_graph(snap)
    reached = g.reachable_types("process")
    assert {"A", "B"} <= reached  # neither overload's type is lost


def test_closure_follows_unqualified_reference_to_namespaced_record() -> None:
    # A signature names the record unqualified ("A"), but the record is defined
    # as "ns::A". The closure must still follow ns::A's fields via the short key.
    snap = AbiSnapshot(
        library="l",
        version="1",
        from_headers=True,
        functions=[
            Function(
                name="entry",
                mangled="entry",
                return_type="void",
                params=[Param(name="a", type="A*", pointer_depth=1)],
                visibility=Visibility.PUBLIC,
            ),
        ],
        types=[
            RecordType(
                name="ns::A",
                kind="class",
                fields=[TypeField(name="inner", type="Inner")],
            ),
            RecordType(name="Inner", kind="struct"),
        ],
    )
    g = build_surface_graph(snap)
    reached = g.reachable_types("entry")
    # Inner is only reachable if "A" resolves ns::A's field refs.
    assert "Inner" in reached


def test_fan_in_not_double_counted_for_namespaced_record() -> None:
    # ns::B has one field of type ns::A. fan_in(ns::A) must be 1, not 2 — the
    # alias key A must not be counted as a second referrer.
    snap = AbiSnapshot(
        library="l",
        version="1",
        from_headers=True,
        functions=[
            Function(
                name="use",
                mangled="use",
                return_type="void",
                params=[Param(name="b", type="ns::B*", pointer_depth=1)],
                visibility=Visibility.PUBLIC,
                source_header="h.h",
                origin=ScopeOrigin.PUBLIC_HEADER,
            ),
        ],
        types=[
            RecordType(
                name="ns::B",
                kind="class",
                fields=[TypeField(name="a", type="ns::A")],
                source_header="h.h",
                origin=ScopeOrigin.PUBLIC_HEADER,
            ),
            RecordType(
                name="ns::A",
                kind="class",
                source_header="h.h",
                origin=ScopeOrigin.PUBLIC_HEADER,
            ),
        ],
    )
    g = build_surface_graph(snap)
    assert g.fan_in("ns::A") == 1
    m = _resolved_metrics(snap)
    # ns::A appears at most once in the top-fan-in listing (not as both A/ns::A).
    names = [n for n, _ in m.top_fan_in]
    assert names.count("ns::A") <= 1
    assert "A" not in names  # the short alias is not listed as a separate type


def test_fan_in_matches_unqualified_field_reference() -> None:
    # ns::B has a field written with the UNQUALIFIED name "A" (common inside a
    # namespace), so type_refs stores only "A". fan_in("ns::A") must still be 1.
    snap = AbiSnapshot(
        library="l",
        version="1",
        from_headers=True,
        functions=[
            Function(
                name="use",
                mangled="use",
                return_type="void",
                params=[Param(name="b", type="ns::B*", pointer_depth=1)],
                visibility=Visibility.PUBLIC,
                source_header="h.h",
                origin=ScopeOrigin.PUBLIC_HEADER,
            ),
        ],
        types=[
            RecordType(
                name="ns::B",
                kind="class",
                fields=[TypeField(name="a", type="A")],  # unqualified
                source_header="h.h",
                origin=ScopeOrigin.PUBLIC_HEADER,
            ),
            RecordType(
                name="ns::A",
                kind="class",
                source_header="h.h",
                origin=ScopeOrigin.PUBLIC_HEADER,
            ),
        ],
    )
    g = build_surface_graph(snap)
    assert g.fan_in("ns::A") == 1  # the unqualified "A" reference still counts


def test_header_coverage_counts_overloads() -> None:
    # foo(int) and foo(double) in the same header are two declared functions.
    snap = AbiSnapshot(
        library="l",
        version="1",
        from_headers=True,
        functions=[
            Function(
                name="foo",
                mangled="_Z3fooi",
                return_type="void",
                params=[Param(name="x", type="int")],
                visibility=Visibility.PUBLIC,
                source_header="api.h",
            ),
            Function(
                name="foo",
                mangled="_Z3food",
                return_type="void",
                params=[Param(name="x", type="double")],
                visibility=Visibility.PUBLIC,
                source_header="api.h",
            ),
        ],
    )
    m = _resolved_metrics(snap)
    api = next(hc for hc in m.header_coverage if hc.header == "api.h")
    assert api.declared == 2  # both overloads, not collapsed to 1
    assert api.exported == 2
    assert m.public_functions == 2


def test_virtual_bases_counted_in_public_types() -> None:
    # D : virtual B. B is reachable through D's public use, so it must be a
    # public type even though it appears only as a virtual base.
    snap = AbiSnapshot(
        library="l",
        version="1",
        from_headers=True,
        functions=[
            Function(
                name="use_d",
                mangled="use_d",
                return_type="void",
                params=[Param(name="d", type="D*", pointer_depth=1)],
                visibility=Visibility.PUBLIC,
                source_header="h.h",
                origin=ScopeOrigin.PUBLIC_HEADER,
            ),
        ],
        types=[
            RecordType(
                name="D",
                kind="class",
                virtual_bases=["B"],
                source_header="h.h",
                origin=ScopeOrigin.PUBLIC_HEADER,
            ),
            RecordType(
                name="B",
                kind="class",
                source_header="h.h",
                origin=ScopeOrigin.PUBLIC_HEADER,
            ),
        ],
    )
    m = _resolved_metrics(snap)
    assert m.public_types == 2  # both D and its virtual base B


def test_public_type_count_for_unqualified_namespaced_reference() -> None:
    # A public method takes "A*" (unqualified) but the record is stored as
    # "ns::A". The public-type count must still include it (Codex P2:
    # canonicalize aliases before the membership test).
    from abicheck.surface_graph import _public_type_counts

    snap = AbiSnapshot(
        library="l",
        version="1",
        from_headers=True,
        functions=[
            Function(
                name="ns::use",
                mangled="_ZN2ns3useEPNS_1AE",
                return_type="void",
                params=[Param(name="a", type="A*", pointer_depth=1)],
                visibility=Visibility.PUBLIC,
                source_header="h.h",
                origin=ScopeOrigin.PUBLIC_HEADER,
            ),
        ],
        types=[
            RecordType(
                name="ns::A",
                kind="class",
                source_header="h.h",
                origin=ScopeOrigin.PUBLIC_HEADER,
            ),
        ],
    )
    records, _enums = _public_type_counts(snap)
    assert records == 1  # ns::A counted despite the unqualified "A" reference


def test_cohesion_merges_unqualified_namespaced_reference() -> None:
    # ns::B has a field of unqualified type "A" (== ns::A). The two records are
    # one connected component, so cohesion must report 1 cluster, not 2.
    snap = AbiSnapshot(
        library="l",
        version="1",
        from_headers=True,
        functions=[
            Function(
                name="use",
                mangled="use",
                return_type="void",
                params=[Param(name="b", type="ns::B*", pointer_depth=1)],
                visibility=Visibility.PUBLIC,
                source_header="h.h",
                origin=ScopeOrigin.PUBLIC_HEADER,
            ),
        ],
        types=[
            RecordType(
                name="ns::B",
                kind="class",
                fields=[TypeField(name="a", type="A")],  # unqualified
                source_header="h.h",
                origin=ScopeOrigin.PUBLIC_HEADER,
            ),
            RecordType(
                name="ns::A",
                kind="class",
                source_header="h.h",
                origin=ScopeOrigin.PUBLIC_HEADER,
            ),
        ],
    )
    m = _resolved_metrics(snap)
    hc = next(c for c in m.header_coverage if c.header == "h.h")
    assert hc.cohesion_clusters == 1  # ns::B -> ns::A is one component


def test_public_type_count_falls_back_when_unresolvable() -> None:
    # An ELF-only snapshot (no header-derived visibility) cannot resolve a
    # public surface, so the raw parsed counts are used (nothing was scoped).
    from abicheck.surface_graph import _public_type_counts

    snap = AbiSnapshot(
        library="l",
        version="1",
        elf_only_mode=True,
        functions=[
            Function(
                name="f",
                mangled="f",
                return_type="void",
                visibility=Visibility.ELF_ONLY,
            ),
        ],
        types=[RecordType(name="Internal", kind="struct")],
        enums=[EnumType(name="E")],
    )
    assert _public_type_counts(snap) == (1, 1)


def test_metrics_header_coverage_and_cohesion() -> None:
    m = _resolved_metrics(_snap())
    by_header = {hc.header: hc for hc in m.header_coverage}
    # api.h declares foo_open, foo_version, Handle, Detail, Widget, Status.
    api = by_header["foo/api.h"]
    assert api.declared == 6
    # foo_open + foo_version resolve to exported symbols.
    assert api.exported == 2
    # Handle→Detail→Widget form one connected cluster; Status is a separate
    # type node (enum, not in the record-ref graph) → 2 clusters.
    assert api.cohesion_clusters >= 1
    # extra.h declares only the Island type, its own singleton cluster.
    assert by_header["foo/extra.h"].cohesion_clusters == 1


def test_top_fan_in_sorted_desc() -> None:
    m = _resolved_metrics(_snap())
    counts = [c for _, c in m.top_fan_in]
    assert counts == sorted(counts, reverse=True)
    assert all(c > 0 for c in counts)


def test_metrics_json_round_trips_through_snapshot() -> None:
    # `surface-report --format json` (deleted CLI command, ADR-043) was a thin
    # `compute_surface_metrics(snap).to_dict()` wrapper — exercise that
    # directly; the JSON shape is the dataclass's own `to_dict()`.
    data = _resolved_metrics(_snap()).to_dict()
    assert data["library"] == "libfoo.so.1"
    assert data["undocumented_exports"] == 1
    assert any(hc["header"] == "foo/api.h" for hc in data["header_coverage"])


def test_surface_report_audit_lists_hygiene_findings() -> None:
    # `surface-report --audit` (deleted CLI command) ran the ADR-035 D8
    # single-release hygiene audit (cross-source checks) via
    # `buildsource.cross_source_checks.run_crosschecks`, unchanged and still used by
    # `scan`'s audit tier — exported_not_public fires for the EXPORT_ONLY
    # symbol once an export table is present.
    from abicheck.buildsource.cross_source_checks import run_crosschecks
    from abicheck.elf_metadata import ElfMetadata, ElfSymbol

    snap = _snap()
    snap.elf = ElfMetadata(
        symbols=[ElfSymbol(name="foo_open"), ElfSymbol(name="foo_undocumented")]
    )
    findings = run_crosschecks(snap).findings
    kinds = {f.kind.value for f in findings}
    assert "exported_not_public" in kinds


def _bare_snap() -> AbiSnapshot:
    # A void/no-param public function and no types/headers — exercises the
    # empty-seed, empty-coverage, and DWARF/ELF-tier branches.
    return AbiSnapshot(
        library="libbare.so",
        version="",
        functions=[
            Function(
                name="bare_noop",
                mangled="bare_noop",
                return_type="void",
                visibility=Visibility.PUBLIC,
            ),
        ],
    )


def test_reachable_types_empty_for_void_root() -> None:
    g = build_surface_graph(_bare_snap())
    assert g.reachable_types("bare_noop") == frozenset()
    assert g.reachable_types("does_not_exist") == frozenset()


def test_metrics_no_headers_no_types() -> None:
    m = _resolved_metrics(_bare_snap())
    assert m.evidence_tier == "elf_only"  # no headers, no dwarf
    assert m.top_fan_in == []
    assert m.header_coverage == []
    assert m.undocumented_export_ratio == 0.0


def test_dwarf_tier_without_headers() -> None:
    from abicheck.dwarf_metadata import DwarfMetadata

    snap = _bare_snap()
    # has_dwarf=True, not a bare DwarfMetadata(): the tier follows collected
    # debug info, and every ELF dump attaches an object either way.
    snap.declarations.debug_layout = DwarfMetadata(has_dwarf=True)
    assert _resolved_metrics(snap).evidence_tier == "dwarf_aware"

    # The complementary half, which this file could not state before: an
    # attached-but-empty object is the elf_only tier, not dwarf_aware.
    empty = _bare_snap()
    empty.declarations.debug_layout = DwarfMetadata()
    assert _resolved_metrics(empty).evidence_tier == "elf_only"


def test_closure_handles_namespaces_diamonds_typedefs_vbases() -> None:
    # ns::A -> B and C (diamond), both -> D; A has a virtual base VB; Alias->A.
    snap = AbiSnapshot(
        library="lib.so",
        version="1",
        from_headers=True,
        functions=[
            Function(
                name="entry",
                mangled="entry",
                return_type="Alias",
                params=[Param(name="x", type="ns::A*", pointer_depth=1)],
                visibility=Visibility.PUBLIC,
            ),
        ],
        types=[
            RecordType(
                name="ns::A",
                kind="class",
                fields=[TypeField(name="b", type="B"), TypeField(name="c", type="C")],
                virtual_bases=["VB"],
            ),
            RecordType(name="B", kind="struct", fields=[TypeField(name="d", type="D")]),
            RecordType(name="C", kind="struct", fields=[TypeField(name="d", type="D")]),
            RecordType(name="D", kind="struct"),
            RecordType(name="VB", kind="struct"),
        ],
        typedefs={"Alias": "ns::A"},
    )
    g = build_surface_graph(snap)
    # Namespaced record indexed under both full name and trailing segment.
    assert "ns::A" in g.types_by_name and "A" in g.types_by_name
    reached = g.reachable_types("entry")
    # Diamond: D reached via both B and C; virtual base + typedef target followed.
    assert {"B", "C", "D", "VB"} <= reached
    assert "VB" in g.type_refs["ns::A"]  # virtual base recorded as a reference


def test_metrics_json_empty_surface() -> None:
    # `surface-report --format json` (deleted CLI command) on an empty
    # surface — exercise `compute_surface_metrics().to_dict()` directly.
    data = _resolved_metrics(_bare_snap()).to_dict()
    assert data["top_fan_in"] == []
    assert data["header_coverage"] == []


# --------------------------------------------------------------------------- #
# ADR-063 Phase 3 D5 -- public_entity_ids threading
# --------------------------------------------------------------------------- #


def _fn_with_id(name, mangled, eid, vis=Visibility.PUBLIC, ret="void", params=()):
    return Function(
        name=name,
        mangled=mangled,
        return_type=ret,
        params=[Param(name=f"a{i}", type=t) for i, t in enumerate(params)],
        visibility=vis,
        entity_id=eid,
    )


class TestPublicEntityIdsDefaultIsUnchanged:
    """``public_entity_ids=None`` (every call site outside ``compare()``'s
    own pipeline) must reproduce the exact pre-Phase-3 behavior -- pinned
    directly against the real, non-trivial fixture the rest of this file
    already exercises, not just an empty snapshot."""

    def test_public_roots_unaffected(self) -> None:
        snap = _snap()
        assert (
            build_surface_graph(snap).public_roots()
            == build_surface_graph(snap, public_entity_ids=None).public_roots()
        )

    def test_metrics_unaffected(self) -> None:
        snap = _snap()
        assert _resolved_metrics(snap) == _resolved_metrics(
            snap, public_entity_ids=None
        )


class TestPublicEntityIdsNarrowsPublicRoots:
    def test_only_matching_id_is_a_root(self) -> None:
        from abicheck.model.identity import entity_id_for_function

        eid_f = entity_id_for_function((), "f", mangled_name="_Z1fv")
        eid_g = entity_id_for_function((), "g", mangled_name="_Z1gv")
        fn_f = _fn_with_id("f", "_Z1fv", eid_f)
        fn_g = _fn_with_id("g", "_Z1gv", eid_g)
        snap = AbiSnapshot(library="l", version="1", functions=[fn_f, fn_g])

        graph = build_surface_graph(snap, public_entity_ids=frozenset({eid_f}))
        assert graph.public_roots() == frozenset({"f"})

    def test_declaration_with_no_matching_id_drops_out_even_if_visibility_public(
        self,
    ) -> None:
        # The two-sided correction this phase exists for: a declaration
        # that IS Visibility.PUBLIC on this snapshot but whose entity_id is
        # not in the resolved set (e.g. removed from the public-header set
        # on the OTHER side of a real compare()) must not be a root.
        from abicheck.model.identity import entity_id_for_function

        eid_f = entity_id_for_function((), "f", mangled_name="_Z1fv")
        fn_f = _fn_with_id("f", "_Z1fv", eid_f)
        snap = AbiSnapshot(library="l", version="1", functions=[fn_f])

        graph = build_surface_graph(snap, public_entity_ids=frozenset())
        assert graph.public_roots() == frozenset()

    def test_reachable_types_still_work_for_a_narrowed_root(self) -> None:
        from abicheck.model.identity import entity_id_for_function

        eid_f = entity_id_for_function((), "f", mangled_name="_Z1fv")
        rec = RecordType(name="Widget", kind="struct")
        fn_f = _fn_with_id("f", "_Z1fv", eid_f, ret="Widget*")
        snap = AbiSnapshot(library="l", version="1", functions=[fn_f], types=[rec])

        graph = build_surface_graph(snap, public_entity_ids=frozenset({eid_f}))
        assert graph.public_roots() == frozenset({"f"})
        assert "Widget" in graph.reachable_types("f")

    def test_excluded_overloads_own_types_do_not_leak_through_an_included_sibling(
        self,
    ) -> None:
        # Two overloads share the demangled name "f": f(Included*) stays in
        # the resolved public set, f(Excluded*) does not (e.g. narrowed out
        # on this side of a real compare() the same way
        # test_declaration_with_no_matching_id_drops_out_even_if_visibility_public
        # exercises for a single declaration). _build_root_seed_types unions
        # overload seed types by name -- unioning first and narrowing the
        # name afterward would leak Excluded's own type through the still-
        # included f(Included*) overload; filtering per-overload before the
        # union (what _build_root_seed_types actually does) must not
        # (Codex/CodeRabbit review, PR #962).
        from abicheck.model.identity import entity_id_for_function

        eid_included = entity_id_for_function((), "f", mangled_name="_Z1fP8Included")
        eid_excluded = entity_id_for_function((), "f", mangled_name="_Z1fP8Excluded")
        fn_included = _fn_with_id(
            "f", "_Z1fP8Included", eid_included, params=["Included*"]
        )
        fn_excluded = _fn_with_id(
            "f", "_Z1fP8Excluded", eid_excluded, params=["Excluded*"]
        )
        rec_included = RecordType(name="Included", kind="struct")
        rec_excluded = RecordType(name="Excluded", kind="struct")
        snap = AbiSnapshot(
            library="l",
            version="1",
            functions=[fn_included, fn_excluded],
            types=[rec_included, rec_excluded],
        )

        graph = build_surface_graph(snap, public_entity_ids=frozenset({eid_included}))
        assert graph.public_roots() == frozenset({"f"})
        reachable = graph.reachable_types("f")
        assert "Included" in reachable
        assert "Excluded" not in reachable


class TestComputeSurfaceMetricsThreading:
    def test_redeclarations_count_once_and_overloads_stay_distinct(self) -> None:
        f = Function(name="f", mangled="_Z1fv", return_type="void", source_header="a.h")
        overload = Function(
            name="f", mangled="_Z1fi", return_type="void", source_header="a.h"
        )
        variable = Variable(
            name="shared", mangled="shared", type="int", source_header="a.h"
        )
        snap = AbiSnapshot(
            library="l",
            version="1",
            functions=[f, overload, f],
            variables=[variable, variable],
        )

        metrics = compute_surface_metrics(snap)
        assert (
            metrics.public_functions,
            metrics.public_variables,
            metrics.exported_symbols,
        ) == (2, 1, 3)
        assert [(h.declared, h.exported) for h in metrics.header_coverage] == [(5, 3)]

    def test_public_functions_counts_by_entity_id_membership(self) -> None:
        from abicheck.model.identity import entity_id_for_function

        eid_f = entity_id_for_function((), "f", mangled_name="_Z1fv")
        eid_g = entity_id_for_function((), "g", mangled_name="_Z1gv")
        fn_f = _fn_with_id("f", "_Z1fv", eid_f)
        fn_g = _fn_with_id("g", "_Z1gv", eid_g)
        snap = AbiSnapshot(library="l", version="1", functions=[fn_f, fn_g])

        metrics = compute_surface_metrics(snap, public_entity_ids=frozenset({eid_f}))
        assert metrics.public_functions == 1
        assert metrics.exported_symbols == 1

    def test_declared_counts_stay_unfiltered_regardless(self) -> None:
        # declared_counts (HeaderCoverage.declared) is never filtered --
        # only exported_counts is. Both functions are declared in "a.h"
        # even though only one is in the resolved public set.
        from abicheck.model.identity import entity_id_for_function

        eid_f = entity_id_for_function((), "f", mangled_name="_Z1fv")
        eid_g = entity_id_for_function((), "g", mangled_name="_Z1gv")
        fn_f = _fn_with_id("f", "_Z1fv", eid_f)
        fn_f.source_header = "a.h"
        fn_g = _fn_with_id("g", "_Z1gv", eid_g)
        fn_g.source_header = "a.h"
        snap = AbiSnapshot(library="l", version="1", functions=[fn_f, fn_g])

        metrics = compute_surface_metrics(snap, public_entity_ids=frozenset({eid_f}))
        coverage = {h.header: h for h in metrics.header_coverage}
        assert coverage["a.h"].declared == 2
        assert coverage["a.h"].exported == 1

    def test_public_types_counts_via_entity_id_when_given(self) -> None:
        from abicheck.model.identity import entity_id_for_type

        eid_rec = entity_id_for_type((), "Widget")
        rec = RecordType(name="Widget", kind="struct", entity_id=eid_rec)
        rec_hidden = RecordType(name="Hidden", kind="struct")
        snap = AbiSnapshot(library="l", version="1", types=[rec, rec_hidden])

        metrics = compute_surface_metrics(snap, public_entity_ids=frozenset({eid_rec}))
        assert metrics.public_types == 1


class TestPublicEntityIdsKindFilter:
    """A resolved ``public_entity_ids`` set legitimately mixes function/
    variable ids with record/enum/typedef ids (``PublicSurfaceQuery.
    resolve()`` collects both) -- ``public_roots()`` must still return a
    clean ``frozenset[str]`` of only function/variable spellings, silently
    excluding the type-kind ids rather than mapping them onto a bogus root
    name. Confirmed to fail against a naive version of ``public_roots()``
    that iterated every id in the set instead of only ever consulting
    ``_root_seed_types`` (built from functions/variables alone)."""

    def test_type_kind_id_in_the_resolved_set_is_not_a_root(self) -> None:
        from abicheck.model.identity import entity_id_for_function, entity_id_for_type

        eid_f = entity_id_for_function((), "f", mangled_name="_Z1fv")
        # A public function's own return type, itself resolved into the set
        # -- exactly PublicSurfaceQuery.resolve()'s documented shape (roots
        # AND reachable record/enum ids together).
        eid_widget = entity_id_for_type((), "Widget")
        fn_f = _fn_with_id("f", "_Z1fv", eid_f, ret="Widget*")
        rec = RecordType(name="Widget", kind="struct", entity_id=eid_widget)
        snap = AbiSnapshot(library="l", version="1", functions=[fn_f], types=[rec])

        graph = build_surface_graph(
            snap, public_entity_ids=frozenset({eid_f, eid_widget})
        )
        # Only "f" -- never "Widget" (a record, not a root-eligible name),
        # even though its EntityId is present in the same resolved set.
        assert graph.public_roots() == frozenset({"f"})
        assert "Widget" in graph.reachable_types("f")


def test_surface_graph_module_imports_nothing_from_policy() -> None:
    """``surface_graph.py`` (root module) stays a leaf the ``policy/``
    layer's ``PublicSurfaceQuery`` calls *into* -- never the reverse. Not
    structurally enforced by ``scripts/check_architecture.py`` (this module
    is unclassified in ``architecture/modules.yaml``, so the layer-boundary
    gate does not evaluate it at all), so this is asserted directly against
    the module's own real, parsed import statements."""
    import ast
    from pathlib import Path

    import abicheck.surface_graph as surface_graph_module

    src = Path(surface_graph_module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    imported_modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported_modules.add(node.module)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imported_modules.add(alias.name)

    assert not any(
        m == "policy" or m.startswith("policy.") or ".policy" in m
        for m in imported_modules
    ), f"surface_graph.py must not import policy/: found {sorted(imported_modules)}"
