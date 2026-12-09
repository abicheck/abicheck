"""ADR-096 S2: which rule explains each surface difference, and that a
difference no finding accounts for stays in the residual."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from abicheck.compare.surface_coverage import (
    KIND_FIELD_COVERAGE,
    classify_coverage,
    owner_names,
)
from abicheck.compare.surface_delta import SurfaceDifference


def _change(kind: str, symbol: str = "", **extra: object) -> SimpleNamespace:
    fields = {"qualified_name": None, "caused_by_type": None, "affected_symbols": None}
    fields.update(extra)
    return SimpleNamespace(kind=SimpleNamespace(value=kind), symbol=symbol, **fields)


def _fn(label: str, field: str = "") -> SurfaceDifference:
    return SurfaceDifference(("declarations", "functions", label), field, None, {})


def _sym(label: str) -> SurfaceDifference:
    return SurfaceDifference(("binary", "elf.symbols", label), "", None, {})


def _rule(diff: SurfaceDifference, *changes: SimpleNamespace) -> str | None:
    [cov] = classify_coverage([diff], changes)
    return cov.rule


@pytest.mark.parametrize(
    ("diff", "change", "rule"),
    [
        # a finding naming the entity itself
        (_fn("_Z3fooi", "params"), _change("func_params_changed", "_Z3fooi"), "named"),
        # a record finding explains a member function's added declaration
        (_fn("_ZN6Widget7recolorEv"), _change("type_added", "Widget"), "owner"),
        # ... a namespaced member, by the record's qualified or leaf name
        (
            _fn("_ZN5mylib10task_groupaSEOS0_"),
            _change("type_added", "mylib::task_group"),
            "owner",
        ),
        (
            _fn("_ZN5mylib10task_groupaSEOS0_"),
            _change("type_added", "task_group"),
            "owner",
        ),
        # ... its constructor and destructor placeholders
        (
            _fn("__abicheck_ctor__ns::T(const T&)"),
            _change("type_removed", "ns::T"),
            "owner",
        ),
        (_fn("~ns::T"), _change("type_removed", "ns::T"), "owner"),
        # ... and the class metadata emitted for it
        (_sym("_ZTV4Base"), _change("type_vtable_changed", "Base"), "owner"),
        (_sym("_ZTI8Renderer"), _change("type_vtable_changed", "Renderer"), "owner"),
        # a kind declared to cover a name-less field
        (
            SurfaceDifference(("binary",), "elf.needed", ["a"], ["a", "b"]),
            _change("needed_added", "libb.so"),
            "kind_field",
        ),
        (
            SurfaceDifference(
                ("binary",), "elf.versions_required.libstdc++.so.6", [], ["X"]
            ),
            _change("symbol_version_required_added", "GLIBCXX_3.4.21"),
            "kind_field",
        ),
    ],
)
def test_each_rule_explains_its_shape(
    diff: SurfaceDifference, change: SimpleNamespace, rule: str
) -> None:
    assert _rule(diff, change) == rule


@pytest.mark.parametrize(
    ("diff", "change"),
    [
        # a finding about another record does not explain this one's member
        (_fn("_ZN6Widget7recolorEv"), _change("type_added", "Gadget")),
        # a kind does not cover a field it never reads
        (
            SurfaceDifference(("binary",), "elf.osabi", "gnu", "sysv"),
            _change("needed_added", "x"),
        ),
        # a thunk has no structural owner, so it is not credited by guess
        (_sym("_ZThn16_N7Derived2f2Ev"), _change("type_vtable_changed", "Derived")),
        # no findings at all
        (_fn("_Z3fooi"), None),
    ],
)
def test_an_unaccounted_difference_stays_in_the_residual(
    diff: SurfaceDifference, change: SimpleNamespace | None
) -> None:
    assert _rule(diff, *([change] if change else [])) is None


def test_named_takes_precedence_over_owner() -> None:
    diff = _fn("_ZN6Widget7recolorEv")
    assert (
        _rule(
            diff,
            _change("func_added", "_ZN6Widget7recolorEv"),
            _change("type_added", "Widget"),
        )
        == "named"
    )


def test_findings_are_matched_by_every_name_field() -> None:
    diff = _fn("_Z3barv")
    for change in (
        _change("x", qualified_name="_Z3barv"),
        _change("x", caused_by_type="_Z3barv"),
        _change("x", affected_symbols=["_Z3barv"]),
    ):
        assert _rule(diff, change) == "named"


def test_owner_names_read_only_the_entity_chain() -> None:
    # The section and family are not entities; a family named like a record
    # must not become an owner.
    assert (
        owner_names(SurfaceDifference(("types", "Widget"), "size_bits", 8, 16))
        == frozenset()
    )


def test_every_kind_field_entry_names_a_section() -> None:
    sections = {"binary", "declarations", "types"}
    for kind, locations in KIND_FIELD_COVERAGE.items():
        assert locations and all(
            sec in sections and field for sec, field in locations
        ), kind


def test_a_location_covers_whole_components_only() -> None:
    # "elf.needed" covers elf.needed and below, never a sibling that merely
    # shares a prefix ("elf.needed_extra").
    change = _change("needed_added", "x")
    assert (
        _rule(SurfaceDifference(("binary",), "elf.needed_extra", 1, 2), change) is None
    )
    assert (
        _rule(SurfaceDifference(("binary",), "elf.needed.0", 1, 2), change)
        == "kind_field"
    )
