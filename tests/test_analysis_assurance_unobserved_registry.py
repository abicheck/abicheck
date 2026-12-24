# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""The unobserved-dimension registry is the one owner of assurance gaps.

Structural: every module under ``policy/analysis_assurance/`` is either a
registered provider or explicitly classified here as a non-dimension axis, so
a new gap module cannot exist unwired (the ``scope_fallback`` incident read
``complete`` for a dump that discarded its headers).

Property: for every status-lowering provider, any snapshot pair that triggers it
-- on either side, in combination with any other provider -- never yields
status ``complete``, and its notes land verbatim and in registry order.
"""

from __future__ import annotations

import dataclasses
import pkgutil
from collections.abc import Callable
from itertools import combinations

import pytest

import abicheck.policy.analysis_assurance as aa_pkg
from abicheck.checker import compare
from abicheck.checker_types import DiffResult
from abicheck.model import AbiSnapshot, Function
from abicheck.model.elf_facts import ElfMetadata
from abicheck.model.export_read import ExportReadState
from abicheck.policy.analysis_assurance import compute_analysis_assurance
from abicheck.policy.analysis_assurance._unobserved import (
    UNOBSERVED_DIMENSIONS,
    collect_unobserved,
)
from abicheck.workflows.analysis_assurance_attach import attach_analysis_assurance

# Modules that are assurance axes with their own status vocabulary (not
# unobserved-dimension gaps), plumbing, or the registry itself. A new module
# must be added either to the registry or, with a reason, here.
NON_DIMENSION_MODULES = {
    "_comparability",  # comparability axis: not_comparable / bounded
    "_compute",  # the rollup that iterates the registry
    "_context",  # header/DWARF/L3 context statuses (own vocabulary)
    "_export_accounting",  # pack accounting counters
    "_fact_set",  # fact-set comparability axis
    "_graph_completeness",  # graph completeness axis
    "_layout",  # layout_unverified_detectors: report field, never lowers status
    "_manifest_layers",  # pack-manifest layer statuses
    "_outputs",  # report projections
    "_result",  # the AnalysisAssurance dataclass
    "_status_ladder",  # the overall-status rollup over the sub-statuses
    "_target_accounting",  # target accounting axis
    "_translation_units",  # TU accounting axis
    "_unobserved",  # the registry
    "_unobserved_finding",  # the registry's leaf record type
}


def test_every_assurance_module_is_registered_or_classified() -> None:
    modules = {m.name for m in pkgutil.iter_modules(aa_pkg.__path__)}
    registered = {p.module.rsplit(".", 1)[1] for p in UNOBSERVED_DIMENSIONS}
    unclassified = modules - registered - NON_DIMENSION_MODULES
    assert not unclassified, (
        f"{sorted(unclassified)}: register it in _unobserved.UNOBSERVED_DIMENSIONS "
        "or classify it in NON_DIMENSION_MODULES with a reason"
    )
    assert not registered & NON_DIMENSION_MODULES
    assert registered <= modules
    assert not (NON_DIMENSION_MODULES - modules), "stale classification"


def test_dimension_ids_are_unique() -> None:
    ids = [p.dimension for p in UNOBSERVED_DIMENSIONS]
    assert len(ids) == len(set(ids))


def _base(version: str) -> AbiSnapshot:
    return AbiSnapshot(library="l", version=version)


# One trigger per registered dimension module: mutate a plain snapshot so the
# provider reports a status-lowering finding for that side.
TRIGGERS: dict[str, Callable[[AbiSnapshot], AbiSnapshot]] = {
    "_extraction_limitations": lambda s: dataclasses.replace(
        s, dump_provenance={"extraction_limitations": ["macro contracts not collected"]}
    ),
    "_template_defaults": lambda s: dataclasses.replace(
        s, ast_producer="castxml", template_default_header_scan=True
    ),
    "_concepts": lambda s: dataclasses.replace(s, cxx_concept_header_scan=True),
    "_scope_fallback": lambda s: dataclasses.replace(s, scope_fallback="no-match"),
    "_unparsed_headers": lambda s: dataclasses.replace(
        s, ast_toolchain={"unparseable_headers_excluded": '["bad.h"]'}
    ),
    "_depth_projection": lambda s: dataclasses.replace(
        s, projection_evidence_gaps=("debug-info subprograms",)
    ),
    "_unreadable_sections": lambda s: dataclasses.replace(
        s, unreadable_sections=(("graph", "failed at extraction"),)
    ),
    "_export_read": lambda s: dataclasses.replace(
        s, elf=ElfMetadata(export_read=ExportReadState.PARTIAL)
    ),
    "_sycl_arguments": lambda s: dataclasses.replace(
        s,
        elf=dataclasses.replace(
            s.elf or ElfMetadata(),
            sycl_kernel_requirements=[
                {
                    "kernels": ["_ZTS1K"],
                    "kernel_arguments": {
                        "target": "spir64",
                        "arguments": {"_ZTS1K": None},
                    },
                }
            ],
        ),
    ),
    "_constexpr": lambda s: dataclasses.replace(
        s,
        from_headers=True,
        functions=[
            *s.declarations.functions,
            Function("api", "_Z3apiv", "void", source_header="api.hpp"),
        ],
    ),
    "_noexcept": lambda s: dataclasses.replace(
        s,
        functions=[
            *s.declarations.functions,
            Function("f", "_Z1fv", "void", is_noexcept=None),
        ],
    ),
}


def test_every_registered_provider_has_a_trigger() -> None:
    registered = {p.module.rsplit(".", 1)[1] for p in UNOBSERVED_DIMENSIONS}
    # The C protocol notes compare both sides and only describe scope.
    # Their pair triggers and gate invariants are exercised separately below.
    assert registered == set(TRIGGERS) | {"_variadic", "_payload", "_macro_values"}


def _apply(names: tuple[str, ...], snap: AbiSnapshot) -> AbiSnapshot:
    for name in names:
        snap = TRIGGERS[name](snap)
    return snap


_CASES = [
    (names, side)
    for k in (1, 2)
    for names in combinations(sorted(TRIGGERS), k)
    for side in ("old", "new", "both")
]


@pytest.mark.parametrize(("names", "side"), _CASES)
def test_a_triggered_dimension_never_reads_complete(
    names: tuple[str, ...], side: str
) -> None:
    old, new = _base("1"), _base("2")
    if side in ("old", "both"):
        old = _apply(names, old)
    if side in ("new", "both"):
        new = _apply(names, new)

    findings = collect_unobserved(old, new)
    triggered = {
        p.module.rsplit(".", 1)[1]
        for p in UNOBSERVED_DIMENSIONS
        for f in findings
        if f.dimension == p.dimension and f.lowers_status
    }
    assert triggered == set(names)
    expected_sides = {"old", "new"} if side == "both" else {side}
    found_sides = {f.side for f in findings if f.lowers_status}
    # Depth-projection items are de-duplicated across sides (attributed to the
    # first side that lost them), so "both" may name only one side there.
    assert found_sides and found_sides <= expected_sides
    if names != ("_depth_projection",):
        assert found_sides == expected_sides

    for status in (
        compute_analysis_assurance(
            DiffResult(old_version="1", new_version="2", library="l"), old, new
        ).status,
        compare(old, new).analysis_assurance.status,
    ):
        assert status != "complete"
        assert status in ("partial", "failed", "not_comparable")

    notes = compare(old, new).analysis_assurance.notes
    reasons = [f.reason for f in findings]
    # Verbatim, contiguous and in registry order.
    start = notes.index(reasons[0])
    assert list(notes[start : start + len(reasons)]) == reasons


def test_coverage_warnings_come_from_coverage_providers_only() -> None:
    old = _apply(tuple(TRIGGERS), _base("1"))
    new = _base("2")
    result = compare(old, new)
    attach_analysis_assurance(result, old, new)
    attach_analysis_assurance(result, old, new)  # idempotent
    coverage = {p.dimension for p in UNOBSERVED_DIMENSIONS if p.coverage_warning}
    expected = [
        f.reason for f in collect_unobserved(old, new) if f.dimension in coverage
    ]
    assert [w for w in result.coverage_warnings if w in expected] == expected
    others = [
        f.reason for f in collect_unobserved(old, new) if f.dimension not in coverage
    ]
    assert not set(others) & set(result.coverage_warnings)


@pytest.mark.parametrize(
    "mode", ["shared", "single", "fixed", "unknown", "private", "no_headers", "renamed"]
)
def test_variadic_scope_note_is_informational_and_requires_a_shared_export(
    mode: str,
) -> None:
    from abicheck.model.fact import Fact

    def side(version: str) -> AbiSnapshot:
        changed = version == "2"
        name = "other" if changed and mode == "renamed" else "entry"
        variadic = (
            {"fixed": False, "unknown": None}.get(mode, True) if changed else True
        )
        fn = Function(name, name, "int", is_variadic=variadic, is_extern_c=True)
        fn.declared_in_headers_fact = Fact.present(True)
        fn.in_public_contract_fact = Fact.present(not (changed and mode == "private"))
        fn.binary_exported_fact = Fact.present(True)
        return AbiSnapshot(
            library="libdemo.so",
            version=version,
            functions=[fn],
            elf=ElfMetadata(),
            from_headers=not (changed and mode == "no_headers"),
        )

    old, new = side("1"), side("2")
    findings = collect_unobserved(None if mode == "single" else old, new)
    notes = [f for f in findings if f.dimension == "C variadic argument protocols"]
    if mode != "shared":
        assert not notes
        return
    (note,) = notes
    assert not note.lowers_status and "entry" in note.reason
    result = compare(old, new)
    assert result.verdict.value == "NO_CHANGE"
    assert not result.changes
    assert result.analysis_assurance.notes.count(note.reason) == 1
    assert note.reason not in result.coverage_warnings


@pytest.mark.parametrize(
    ("spelling", "expected"),
    [
        ("const void *", True),
        ("void*restrict", True),
        ("volatile void *const", True),
        ("Bytes", True),
        ("Opaque *", True),
        ("const Bytes", True),
        ("Bytes *", False),
        ("void **", False),
        ("void (*)(int)", False),
        ("void *(*)(int)", False),
        ("struct Payload *", False),
        ("int *", False),
        ("Cycle", False),
        ("Ambiguous", False),
    ],
)
def test_payload_scope_uses_retained_erased_slots(
    spelling: str, expected: bool
) -> None:
    from abicheck.model import Param
    from abicheck.model.fact import Fact

    def side(version: str) -> AbiSnapshot:
        def export(name: str, types: list[str]) -> Function:
            f = Function(
                name,
                name,
                "int",
                params=[Param("p" + str(i), t) for i, t in enumerate(types)],
                is_extern_c=name != "cpp",
            )
            f.declared_in_headers_fact = Fact.present(name != "undeclared")
            f.in_public_contract_fact = Fact.present(name != "private")
            f.binary_exported_fact = Fact.present(name != "inline")
            return f

        return AbiSnapshot(
            library="libdemo.so",
            version=version,
            functions=[
                export("entry", ["unsigned", spelling]),
                export(
                    "moved", ["void *", "int"] if version == "1" else ["int", "void *"]
                ),
                export("old_only", ["void *"] if version == "1" else ["int *"]),
                *(
                    export(name, ["void *"])
                    for name in ("private", "inline", "undeclared", "cpp")
                ),
            ],
            typedefs={"Opaque": "void", "Bytes": "const Opaque*", "Cycle": "Cycle"},
            typedefs_qualified={"A::Ambiguous": "void *", "B::Ambiguous": "int *"},
            elf=ElfMetadata(),
            from_headers=True,
        )

    old, new = side("1"), side("2")

    def payload_notes(left: AbiSnapshot | None, right: AbiSnapshot) -> list[str]:
        return [
            f.reason
            for f in collect_unobserved(left, right)
            if f.dimension == "C void pointer payloads"
        ]

    assert not payload_notes(None, new)
    assert not payload_notes(old, dataclasses.replace(new, from_headers=False))
    assert not payload_notes(dataclasses.replace(old, elf=None), new)
    notes = payload_notes(old, new)
    if expected:
        (reason,) = notes
        assert "1 shared export" in reason and "'entry'" in reason
    else:
        assert not notes
