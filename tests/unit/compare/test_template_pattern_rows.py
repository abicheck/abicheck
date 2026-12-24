# SPDX-License-Identifier: Apache-2.0
"""Which record findings a template's positional rows answer for."""

from __future__ import annotations

import pytest

from abicheck.compare.template_pattern_rows import defer_to_pattern_rows
from abicheck.model import AbiSnapshot, source_name_table as keys
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.identity import EntityId, EntityKind, Namespace, Record

NS = Namespace("n")
SIG = ("sig", "T")


def rows(value: str | None, row: str) -> AbiSnapshot:
    table = {keys.TEMPLATES_MODELLED: "", **({} if value is None else {row: value})}
    return AbiSnapshot(library="l", version="1", cxx_source_names=table)


def finding(kind: ChangeKind, symbol: str, entity: EntityId | None) -> Change:
    return Change(kind=kind, symbol=symbol, description="d", entity_id=entity)


def function(leaf: str, *scope: Namespace | Record) -> EntityId:
    return EntityId(scope, EntityKind.FUNCTION, leaf, SIG)


BOX = Record("Box<T>")
K = ChangeKind
CASES = [
    (K.FUNC_RETURN_CHANGED, "f", function("f", NS), "template-function n::f", "n::f"),
    (
        K.FUNC_PARAMS_CHANGED,
        "Box",
        function("Box", NS, BOX),
        "template-function n::Box::{ctor}",
        "n::Box::Box",
    ),
    (
        K.TYPEDEF_REMOVED,
        "Ptr",
        EntityId((NS,), EntityKind.TYPEDEF, "Ptr"),
        "template-alias n::Ptr",
        "n::Ptr",
    ),
]


@pytest.mark.parametrize(("kind", "symbol", "entity", "row", "reported"), CASES)
def test_the_rows_answer_for_a_pattern(kind, symbol, entity, row, reported) -> None:  # type: ignore[no-untyped-def]
    change = finding(kind, symbol, entity)
    old = rows("a", row)
    # Equal rows: only the parameter's name changed. Different rows were judged.
    assert defer_to_pattern_rows([change], old, rows("a", row)) == []
    assert defer_to_pattern_rows([change], old, rows("b", row)) == []
    # Gone: one finding, the row's, when it was reported.
    gone = rows(None, row)
    assert defer_to_pattern_rows([change], old, gone) == [change]
    own = finding(K.INLINE_FUNCTION_REMOVED, reported, None)
    assert defer_to_pattern_rows([change, own], old, gone) == [own]
    # A declaration without a row keeps what its detector said.
    assert defer_to_pattern_rows([change], gone, old) == [change]


@pytest.mark.parametrize("kind", [K.TYPE_FIELD_TYPE_CHANGED, K.TYPE_BASE_CHANGED])
def test_a_layout_finding_goes_only_when_the_layout_is_the_same(kind) -> None:  # type: ignore[no-untyped-def]
    row = "template-class n::Box"
    change = finding(kind, "n::Box", EntityId((NS,), EntityKind.TYPE, "Box"))
    assert defer_to_pattern_rows([change], rows("a", row), rows("a", row)) == []
    assert defer_to_pattern_rows([change], rows("a", row), rows("b", row)) == [change]


def test_a_destructor_follows_its_class_and_an_overload_set_its_constructor() -> None:
    row = "template-class n::Box"
    dtor = finding(K.FUNC_REMOVED, "~Box<T>", function("~Box<T>", NS, BOX))
    assert defer_to_pattern_rows([dtor], rows("a", row), rows("a", row)) == []
    row = "template-function n::Box::{ctor}"
    rerouted = finding(K.OVERLOAD_SET_REROUTED, "n::Box", None)
    assert defer_to_pattern_rows([rerouted], rows("a", row), rows("a", row)) == []
    assert defer_to_pattern_rows([rerouted], rows("a", row), rows("b", row)) == [
        rerouted
    ]


def test_everything_else_is_kept() -> None:
    row = "template-function n::f"
    same = rows("a", row)
    concrete = finding(K.FUNC_REMOVED, "_ZN1n1fEv", function("f", NS))
    nameless = finding(K.FUNC_REMOVED, "f", None)
    other = finding(K.VAR_REMOVED, "f", function("f", NS))
    assert defer_to_pattern_rows([other], same, same) == [other]
    kept = [concrete, nameless, other]
    assert defer_to_pattern_rows(kept, same, same) == kept
    pattern = finding(K.FUNC_REMOVED, "f", function("f", NS))
    unmodelled = AbiSnapshot(library="l", version="1", cxx_source_names={row: "a"})
    missing = AbiSnapshot(library="l", version="1")
    assert defer_to_pattern_rows([pattern], unmodelled, unmodelled) == [pattern]
    assert defer_to_pattern_rows([pattern], missing, same) == [pattern]
