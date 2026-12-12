"""ADR-096 measurement: which types count as outside the public surface."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

TOOL = (
    Path(__file__).resolve().parent.parent / "scripts" / "measure_surface_residual.py"
)


def _tool():
    spec = importlib.util.spec_from_file_location("measure_surface_residual", TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _rec(name: str, qualified: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(name=name, qualified_name=qualified)


def _snap(*recs: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(declarations=SimpleNamespace(types=list(recs), enums=[]))


def test_a_namespaced_record_is_named_by_its_qualified_identity() -> None:
    # castxml: bare ``name``, qualified ``qualified_name``. The extension and
    # the coverage subject say ``ns::Internal``, so that must be in the set.
    snap = _snap(_rec("Internal", "ns::Internal"), _rec("Api", "ns::Api"))
    surface = SimpleNamespace(public_types={"Api", "ns::Api"})
    assert _tool().nonpublic_type_identities([snap], [surface]) == {"ns::Internal"}


def test_a_record_public_on_either_side_or_spelling_is_public() -> None:
    old = _snap(_rec("W", "ns::W"))
    new = _snap(_rec("W", "ns::W"))
    for public in ({"ns::W"}, {"W"}):
        surfaces = [
            SimpleNamespace(public_types=set()),
            SimpleNamespace(public_types=public),
        ]
        assert _tool().nonpublic_type_identities([old, new], surfaces) == set()


def test_a_dwarf_record_is_named_by_its_name() -> None:
    snap = _snap(_rec("ns::Impl"))
    surface = SimpleNamespace(public_types=set())
    assert _tool().nonpublic_type_identities([snap], [surface]) == {"ns::Impl"}


def test_reachability_scoping_needs_typed_roots_on_every_side() -> None:
    tool = _tool()

    def surface(resolvable: bool, roots: bool) -> SimpleNamespace:
        return SimpleNamespace(resolvable=resolvable, has_typed_roots=roots)

    assert tool.reachability_scoping_available([surface(True, True)] * 2)
    # an export-table-only side reaches nothing: no record may look private
    assert not tool.reachability_scoping_available(
        [surface(True, True), surface(True, False)]
    )
    assert not tool.reachability_scoping_available(
        [surface(False, True), surface(True, True)]
    )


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
    tool = _tool()
    eid = SimpleNamespace(
        scope=[SimpleNamespace(name=n) for n in scope], leaf_name=leaf
    )
    assert tool.entity_id_spelling(eid) == spelling
    assert tool.entity_id_spelling(None) is None
