"""ADR-096 measurement: which types count as outside the public surface."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from abicheck.buildsource.source_graph import GraphNode, SourceGraphSummary
from abicheck.model import AbiSnapshot, Fact, RecordType
from abicheck.model.identity import Anonymous, EntityId, EntityKind, Namespace
from abicheck.storage.snapshot_codec import sectioned_document_for_write
from abicheck.workflows.surface_residual import (
    classify_surface_residual,
    entity_id_spelling,
    nonpublic_type_identities,
    reachability_scoping_available,
    uninstantiated_specializations,
)
from abiforge import coverage as cov


def _rec(name: str, qualified: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(name=name, qualified_name=qualified)


def _snap(*recs: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(declarations=SimpleNamespace(types=list(recs), enums=[]))


def test_a_namespaced_record_is_named_by_its_qualified_identity() -> None:
    # castxml: bare ``name``, qualified ``qualified_name``. The extension and
    # the coverage subject say ``ns::Internal``, so that must be in the set.
    snap = _snap(_rec("Internal", "ns::Internal"), _rec("Api", "ns::Api"))
    surface = SimpleNamespace(public_types={"Api", "ns::Api"})
    assert nonpublic_type_identities([snap], [surface]) == {"ns::Internal"}


def test_a_record_public_on_either_side_or_spelling_is_public() -> None:
    old = _snap(_rec("W", "ns::W"))
    new = _snap(_rec("W", "ns::W"))
    for public in ({"ns::W"}, {"W"}):
        surfaces = [
            SimpleNamespace(public_types=set()),
            SimpleNamespace(public_types=public),
        ]
        assert nonpublic_type_identities([old, new], surfaces) == set()


def test_a_dwarf_record_is_named_by_its_name() -> None:
    snap = _snap(_rec("ns::Impl"))
    surface = SimpleNamespace(public_types=set())
    assert nonpublic_type_identities([snap], [surface]) == {"ns::Impl"}


def test_reachability_scoping_needs_typed_roots_on_every_side() -> None:
    def surface(resolvable: bool, roots: bool) -> SimpleNamespace:
        return SimpleNamespace(resolvable=resolvable, has_typed_roots=roots)

    assert reachability_scoping_available([surface(True, True)] * 2)
    # an export-table-only side reaches nothing: no record may look private
    assert not reachability_scoping_available(
        [surface(True, True), surface(True, False)]
    )
    assert not reachability_scoping_available(
        [surface(False, True), surface(True, True)]
    )


def test_surface_residual_control_is_reported_without_affecting_the_floor(
    tmp_path: Path,
) -> None:
    edit = cov.CellRecord(
        tier="pr",
        seed="c_core",
        config="gcc-headers",
        op="append_function",
        status="ran",
        cls="agree",
        cell="edited",
        expected=("FUNC_ADDED",),
        produced=("FUNC_ADDED",),
        surface_residual={
            "differences": 2,
            "explained": 1,
            "out_of_scope": 0,
            "unexplained": 1,
            "details": [
                {"entity": ["declarations", "functions", "f"], "field": "params"}
            ],
        },
    )
    control = cov.CellRecord(
        tier="pr",
        seed="c_core",
        config="gcc-headers",
        cell="no-op",
        op="no-op",
        status="control",
        surface_residual={
            "differences": 1,
            "explained": 0,
            "out_of_scope": 1,
            "unexplained": 0,
            "out_of_scope_by_reason": {"evidence_collection_changed": 1},
            "details": [{"entity": ["declarations"], "field": "extensions.example"}],
        },
    )
    for record in (edit, control):
        cov.write_record(record, tmp_path)
    records = cov.load_records([tmp_path])
    by_cell = {record.cell: record.surface_residual for record in records}
    assert by_cell == {
        "edited": edit.surface_residual,
        "no-op": control.surface_residual,
    }
    ledger = {"verified_floor": {"pr": ["FUNC_ADDED"]}}
    rep = cov.report(records, ledger, ["pr"])
    regular = cov.report([edit], ledger, ["pr"])
    assert rep["tiers"] == regular["tiers"]
    assert rep["floor_problems"] == regular["floor_problems"] == {"pr": []}
    assert "**1 surface difference** (expected 0)" in cov.summary_markdown(rep)


@pytest.mark.parametrize(
    ("scope", "leaf", "spelling"),
    [
        (["fmt", "detail"], "buffer", "fmt::detail::buffer"),
        ([], "Widget", "Widget"),
        (["ns", None], "X", None),  # an anonymous scope has no spelling
        (["ns"], "", None),
    ],
)
def test_entity_id_spelling_skips_inline_namespaces_by_construction(
    scope: list, leaf: str, spelling: str | None
) -> None:
    eid = SimpleNamespace(
        scope=[SimpleNamespace(name=n) for n in scope], leaf_name=leaf
    )
    assert entity_id_spelling(eid) == spelling
    assert entity_id_spelling(None) is None


def test_a_nonpublic_record_is_also_named_by_its_entity_id_spelling() -> None:
    # ``fmt::v12::detail::buffer``: the entity id's scope omits the inline
    # namespace, and the structural diff labels the record that way.
    rec = SimpleNamespace(
        name="buffer",
        qualified_name="fmt::v12::detail::buffer",
        entity_id=SimpleNamespace(
            scope=[SimpleNamespace(name="fmt"), SimpleNamespace(name="detail")],
            leaf_name="buffer",
        ),
    )
    surface = SimpleNamespace(public_types=set())
    assert nonpublic_type_identities([_snap(rec)], [surface]) == {
        "fmt::v12::detail::buffer",
        "fmt::detail::buffer",
    }


def _box(fact: Fact[bool], scope: str = "ns", entity_id: object = None) -> RecordType:
    return RecordType(
        name="Box<double>",
        kind="struct",
        size_bits=64,
        qualified_name=f"{scope}::Box<double>",
        specialization_declared_fact=fact,
        entity_id=entity_id,
    )


def _abi(version: str, types: list[RecordType], *templates: str) -> AbiSnapshot:
    graph = SourceGraphSummary()
    for name in templates:
        graph.add_node(GraphNode(id=f"type://{name}", kind="record_type"))
    return AbiSnapshot(
        library="libx.so",
        version=version,
        types=types,
        from_headers=True,
        surface_graph=graph,
    )


@pytest.mark.parametrize(
    ("primary_declared", "expected"),
    [(True, {"ns::Box<double>"}), (False, set())],
)
def test_uninstantiated_specializations_need_a_still_declared_primary(
    primary_declared: bool, expected: set[str]
) -> None:
    old = _abi("1", [_box(Fact.present(False))])
    new = _abi("2", [], *(("ns::Box",) if primary_declared else ()))
    assert uninstantiated_specializations(old, new) == expected


@pytest.mark.parametrize(
    ("scope", "entity_scope", "expected"),
    [
        # inline namespace: the entity id omits ``v12``
        (
            "fmt::v12",
            (Namespace("fmt"),),
            {"fmt::v12::Box<double>", "fmt::Box<double>"},
        ),
        # no inline namespace: both spellings coincide
        ("ns", (Namespace("ns"),), {"ns::Box<double>"}),
        # an anonymous scope segment has no entity-id spelling
        (
            "ns",
            (Namespace("ns"), Anonymous(kind="namespace", ordinal=0)),
            {"ns::Box<double>"},
        ),
    ],
)
def test_uninstantiated_specializations_include_the_entity_id_spelling(
    scope: str, entity_scope: tuple[Namespace | Anonymous, ...], expected: set[str]
) -> None:
    eid = EntityId(scope=entity_scope, kind=EntityKind.TYPE, leaf_name="Box<double>")
    old = _abi("1", [_box(Fact.present(False), scope, eid)])
    new = _abi("2", [], f"{scope}::Box")
    assert uninstantiated_specializations(old, new) == expected


def test_classify_surface_residual_reports_each_recorded_difference() -> None:
    old = _abi("1", [_box(Fact.present(True))])
    new = _abi("2", [])
    old_doc = sectioned_document_for_write(old)
    new_doc = sectioned_document_for_write(new)
    assert classify_surface_residual(old, old, old_doc, old_doc, []) == []
    coverage = classify_surface_residual(old, new, old_doc, new_doc, [])
    # the removed record is a difference; with no finding to explain it,
    # nothing may count as explained
    assert coverage
    assert not any(c.explained for c in coverage)
