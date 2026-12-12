"""ADR-096: a finding explains only the entity its most qualified name gives.

A finding often spells its subject twice: bare in ``symbol`` (``Widget``)
and qualified in ``qualified_name`` (``a::Widget``). The bare spelling alone
would match every ``Widget`` in every namespace, so a change in
``b::Widget`` would read as explained by a finding about ``a::Widget``.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from abicheck.compare.surface_coverage import classify_coverage, finding_names
from abicheck.compare.surface_delta import SurfaceDifference

_NAMESPACES = ("a", "b", "outer::a", "outer::b")


def _finding(qualified: str, *, bare: str | None = None) -> SimpleNamespace:
    leaf = qualified.rsplit("::", 1)[-1]
    return SimpleNamespace(
        kind=SimpleNamespace(value="type_size_changed"),
        symbol=bare if bare is not None else leaf,
        qualified_name=qualified,
        caused_by_type=None,
        affected_symbols=None,
    )


def _mangled_vtable(ns: str, leaf: str) -> str:
    parts = [*ns.split("::"), leaf]
    return "_ZTVN" + "".join(f"{len(p)}{p}" for p in parts) + "E"


def _diffs(ns: str) -> list[SurfaceDifference]:
    """The record itself and an owner-matched artifact of ``ns::Widget``."""
    return [
        SurfaceDifference(("types", "record", f"{ns}::Widget"), "size_bits", 8, 16),
        SurfaceDifference(
            ("binary", "elf.symbols", _mangled_vtable(ns, "Widget")), "size", 8, 16
        ),
    ]


@pytest.mark.parametrize("finding_ns", _NAMESPACES)
@pytest.mark.parametrize("entity_ns", _NAMESPACES)
def test_explained_only_in_the_findings_own_namespace(
    finding_ns: str, entity_ns: str
) -> None:
    cover = classify_coverage(_diffs(entity_ns), [_finding(f"{finding_ns}::Widget")])
    explained = {c.rule is not None for c in cover}
    # Oracle, on the spelled-out namespaces: a finding gives at most the
    # scope it knows, so it names its own scope or any scope ending in it.
    own = entity_ns == finding_ns or entity_ns.endswith("::" + finding_ns)
    assert explained == {own}


@pytest.mark.parametrize("entity_ns", _NAMESPACES)
def test_a_finding_that_only_gives_the_bare_name_still_matches_any_scope(
    entity_ns: str,
) -> None:
    """Nothing tells the scopes apart, so the bare name keeps its reach."""
    bare_only = SimpleNamespace(
        kind=SimpleNamespace(value="type_size_changed"),
        symbol="Widget",
        qualified_name=None,
        caused_by_type=None,
        affected_symbols=None,
    )
    assert all(
        c.rule is not None for c in classify_coverage(_diffs(entity_ns), [bare_only])
    )


def test_a_partially_qualified_spelling_is_dropped_for_the_full_one() -> None:
    names = finding_names([_finding("outer::a::Widget", bare="a::Widget")])
    assert names == frozenset({"outer::a::Widget"})


def test_spellings_of_different_entities_are_all_kept() -> None:
    change = _finding("a::Widget")
    change.caused_by_type = "a::Gadget"
    change.affected_symbols = ["_ZN1a6WidgetC1Ev"]
    assert finding_names([change]) == frozenset(
        {"a::Widget", "a::Gadget", "_ZN1a6WidgetC1Ev"}
    )
