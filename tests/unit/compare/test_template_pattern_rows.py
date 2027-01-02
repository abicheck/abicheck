# SPDX-License-Identifier: Apache-2.0
"""Which record findings a template's positional rows answer for."""

from __future__ import annotations

import json

import pytest

from abicheck.compare.template_pattern_rows import defer_to_pattern_rows
from abicheck.model import (
    AbiSnapshot,
    RecordType,
    TypeField,
    source_name_table as keys,
)
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.change_catalog.registry import Verdict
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
def test_a_layout_finding_is_the_rows_when_both_sides_have_one(kind) -> None:  # type: ignore[no-untyped-def]
    row = "template-class n::Box"
    change = finding(kind, "n::Box", EntityId((NS,), EntityKind.TYPE, "Box"))
    own = finding(kind, "n::Box", None)
    assert defer_to_pattern_rows([change], rows("a", row), rows("a", row)) == []
    changed = rows("a", row), rows("b", row)
    assert defer_to_pattern_rows([change, own], *changed) == [own]
    # An instance is laid out on its own.
    instance = finding(kind, "Box<int>", EntityId((NS,), EntityKind.TYPE, "Box<int>"))
    assert defer_to_pattern_rows([instance], *changed) == [instance]


@pytest.mark.parametrize(
    ("kind", "entity", "leaf"),
    [
        (K.FUNC_STATIC_CHANGED, EntityKind.FUNCTION, "cap"),
        (K.VAR_TYPE_CHANGED, EntityKind.VARIABLE, "cnt"),
        (K.ENUM_MEMBER_VALUE_CHANGED, EntityKind.ENUM, "E"),
        (K.ABI_EQUIVALENT_TYPE_CHANGED, EntityKind.VARIABLE, "cnt"),
    ],
)
def test_a_member_finding_is_the_rows_unless_a_specialization_owns_it(
    kind: ChangeKind, entity: EntityKind, leaf: str
) -> None:
    table = rows("{}", "pattern-facts n::Box")
    pattern = finding(kind, leaf, EntityId((NS, Record("Box")), entity, leaf))
    assert defer_to_pattern_rows([pattern], table, table) == []
    own = finding(kind, leaf, EntityId((NS, Record("Box<int>")), entity, leaf))
    plain = finding(kind, leaf, EntityId((NS, Record("Other")), entity, leaf))
    assert defer_to_pattern_rows([own, plain], table, table) == [own, plain]


def test_one_member_change_is_stated_once_by_the_exported_instance() -> None:
    table = rows("[[], []]", "template-class n::Box")
    row = finding(K.FUNC_STATIC_CHANGED, "n::Box::cap()", None)
    other = finding(K.FUNC_STATIC_CHANGED, "n::Box::len()", None)
    instance = finding(
        K.FUNC_STATIC_CHANGED,
        "_ZN1n3BoxIiE3capEv",
        EntityId((), EntityKind.FUNCTION, "", ("mangled", "_ZN1n3BoxIiE3capEv")),
    )
    assert defer_to_pattern_rows([row, other, instance], table, table) == [
        other,
        instance,
    ]


def test_a_destructor_follows_its_class_and_an_overload_set_its_constructor() -> None:
    row = "template-class n::Box"
    dtor = finding(K.FUNC_REMOVED, "~Box<T>", function("~Box<T>", NS, BOX))
    assert defer_to_pattern_rows([dtor], rows("a", row), rows("a", row)) == []
    row = "template-function n::Box::{ctor}"
    rerouted = finding(K.OVERLOAD_SET_REROUTED, "n::Box", None)
    assert defer_to_pattern_rows([rerouted], rows("a", row), rows("a", row)) == []
    # Different rows with no finding: every old overload still has its successor.
    assert defer_to_pattern_rows([rerouted], rows("a", row), rows("b", row)) == []
    lost = finding(K.HEADER_ONLY_FUNCTION_PARAMS_CHANGED, "n::Box::Box", None)
    assert defer_to_pattern_rows([rerouted, lost], rows("a", row), rows("b", row)) == [
        rerouted,
        lost,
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


@pytest.mark.parametrize(
    ("template", "members", "one"),
    [
        ("Box", ["a", "b"], True),
        ("Box", ["a", "c"], False),
        ("Crate", ["a", "b"], False),
    ],
)
@pytest.mark.parametrize(
    ("written", "row"),
    [
        ("std::enable_if_t<T::f>", "typename enable_if<T::f, void>::type"),
        ("Buffer<T, non-type-parameter-0-1>", "Buffer<T, Count>"),
        ("T *", "T *"),
        ("T> requires Callable<T", "T"),
    ],
)
def test_a_specialization_under_two_spellings_is_one_finding(
    written: str, row: str, template: str, members: list[str], one: bool
) -> None:
    name = f"Box<type-parameter-0-0, {written}>"
    key = f"template-class n::{template}<type-parameter-0-0, {row}>"
    record = finding(K.TYPE_FIELD_REMOVED, name, EntityId((NS,), EntityKind.TYPE, name))
    pattern = finding(K.TYPE_FIELD_REMOVED, key.partition(" ")[2], None)

    def side(fields: list[str]) -> AbiSnapshot:
        shape = [[], [[field, "int"] for field in fields]]
        snapshot = rows(json.dumps(shape), key)
        recorded = ["a", "b"][: len(fields)]
        snapshot.declarations.types = [
            RecordType(
                name=name,
                qualified_name=f"n::{name}",
                kind="struct",
                fields=[TypeField(name=field, type="int") for field in recorded],
            )
        ]
        return snapshot

    kept = defer_to_pattern_rows([record, pattern], side(members), side(["a"]))
    same_name = template == "Box" and written == row
    assert kept == ([record] if one or same_name else [record, pattern])


def _patterns(members: dict[str, list[str]], *records: tuple[str, str]) -> AbiSnapshot:
    """A template ``n::Box`` with the patterns *members*, and pattern *records*
    that hold one field each."""
    table = {
        keys.TEMPLATES_MODELLED: "",
        keys.TEMPLATE_MEMBERS + "n::Box": json.dumps(members),
    }
    types = [
        RecordType(name=name, kind="class", fields=[TypeField(name=field, type="int")])
        for name, field in records
    ]
    return AbiSnapshot(library="l", version="1", cxx_source_names=table, types=types)


ROW = "type-param-0, typename enable_if<is_integral<type-param-0>::value>::type"
RECORD = "n::Box<type-parameter-0-0, enable_if_t<is_integral<type-parameter-0-0>>>"


@pytest.mark.parametrize(
    ("members", "records", "one_finding"),
    [
        # The record keeps the alias that the row resolved.
        ({ROW: ["count", "get"]}, [(RECORD, "count")], True),
        # Another record spells its own row; the one that is left is paired.
        (
            {ROW: ["count"], "type-param-0 *": ["count"]},
            [(RECORD, "count"), ("n::Box<type-parameter-0-0 *>", "count")],
            True,
        ),
        # The row lacks the record's field: it describes another pattern.
        ({ROW: ["other"]}, [(RECORD, "count")], False),
        # Two rows could be meant.
        ({ROW: ["count"], "type-param-0 &": ["count"]}, [(RECORD, "count")], False),
    ],
)
def test_a_pattern_spelled_through_an_alias_is_reported_once(  # type: ignore[no-untyped-def]
    members, records, one_finding
) -> None:
    side = _patterns(members, *records)
    row = finding(K.CLASS_TEMPLATE_SPECIALIZATION_CHANGED, f"n::Box<{ROW}>", None)
    leaf = RECORD.removeprefix("n::")
    entity = EntityId((NS,), EntityKind.TYPE, leaf)
    record = finding(K.TYPE_REMOVED, RECORD, entity)
    kept = defer_to_pattern_rows([row, record], side, _patterns({}))
    assert kept == ([row] if one_finding else [row, record])
    # Without a finding on the row, the record's own finding is the only one.
    assert defer_to_pattern_rows([record], side, _patterns({})) == [record]


def _specialized(spelled: str, listed: str, *fields: str) -> AbiSnapshot:
    """``n::Box`` with one partial specialization, spelled as each row family does,
    and a second one that nothing edits."""
    laid_out = json.dumps([[], [[field, "int"] for field in fields]])
    members = {listed: list(fields), "type-param-0 *": ["other"]}
    table = {
        keys.TEMPLATES_MODELLED: "",
        f"template-class n::Box<{spelled}>": laid_out,
        "template-class n::Box<type-parameter-0-0 *>": '[[], [["other", "int"]]]',
        "template-members n::Box": json.dumps(members),
    }
    return AbiSnapshot(library="l", version="1", cxx_source_names=table)


@pytest.mark.parametrize("verdict", [Verdict.BREAKING, Verdict.API_BREAK])
@pytest.mark.parametrize(
    "kind", [K.TYPE_FIELD_REMOVED, K.TYPE_FIELD_TYPE_CHANGED, K.TYPE_BASE_CHANGED]
)
@pytest.mark.parametrize(
    ("spelled", "listed"),
    [
        ("type-parameter-0-0 &", "type-param-0 &"),
        ("Set<non-type-parameter-0-0>", "Set<type-param-0>"),
        ("class-non-type-parameter-0-0", "type-param-0"),
        ("auto-non-type-parameter-0-0", "type-param-0"),
        ("auto-pointer-non-type-parameter-0-0", "type-param-0"),
        ("template-parameter-0-0<int>", "type-param-0<int>"),
        # A members row can keep the spelling of a template parameter.
        (
            "template-parameter-0-0<A<non-type-parameter-0-1>>",
            "template-parameter-0-0<A<type-param-1>>",
        ),
        ("is_same_v<type-parameter-0-0, int>", "is_same<type-param-0, int>::value"),
    ],
)
def test_one_edit_of_a_partial_specialization_is_one_finding(
    spelled: str, listed: str, kind: ChangeKind, verdict: Verdict
) -> None:
    old = _specialized(spelled, listed, "kept", "gone")
    new = _specialized(spelled, listed, "kept")
    selected = finding(
        K.CLASS_TEMPLATE_SPECIALIZATION_CHANGED, f"n::Box<{listed}>", None
    )
    selected.effective_verdict = verdict
    row = finding(kind, f"n::Box<{spelled}>", None)
    sibling = finding(kind, "n::Box<type-parameter-0-0 *>", None)
    # A break is not left out in favor of a finding with a lower grade.
    stated = [selected] if verdict is Verdict.BREAKING else [selected, row]
    assert defer_to_pattern_rows([selected, row, sibling], old, new) == [
        *stated,
        sibling,
    ]
    assert defer_to_pattern_rows([row, sibling], old, new) == [row, sibling]


@pytest.mark.parametrize("verdict", [None, Verdict.API_BREAK, Verdict.BREAKING])
@pytest.mark.parametrize("kind", [K.TYPE_VTABLE_CHANGED, K.TYPE_BECAME_ABSTRACT])
def test_a_change_the_specialization_finding_cannot_state_is_kept(
    kind: ChangeKind, verdict: Verdict | None
) -> None:
    side = _specialized("type-parameter-0-0 &", "type-param-0 &", "kept")
    selected = finding(
        K.CLASS_TEMPLATE_SPECIALIZATION_CHANGED, "n::Box<type-param-0 &>", None
    )
    selected.effective_verdict = verdict
    row = finding(kind, "n::Box<type-parameter-0-0 &>", None)
    assert defer_to_pattern_rows([selected, row], side, side) == [selected, row]


@pytest.mark.parametrize(
    ("changed", "row", "one_finding"),
    [
        # The specialization's row does not say that a parameter is a value.
        (
            "Tile<type-parameter-0-0, non-type-parameter-0-1>",
            "Tile<type-param-0, type-param-1>",
            True,
        ),
        ("type-parameter-0-0, is_same_v<type-parameter-0-0, int>", ROW, True),
        # Another specialization keeps its finding.
        ("type-parameter-0-0 &", "type-param-0 *", False),
    ],
)
@pytest.mark.parametrize("member", ["", "::get(int)"])
def test_a_class_row_does_not_restate_its_specialization(
    changed: str, row: str, one_finding: bool, member: str
) -> None:
    pattern = f"n::Box<{changed}>"
    side = _patterns({row: ["count" if one_finding else "other"]})
    side.cxx_source_names = {
        **(side.cxx_source_names or {}),
        keys.TEMPLATE_CLASS + pattern: json.dumps([[], [["count", "int"]]]),
    }
    own = finding(K.CLASS_TEMPLATE_SPECIALIZATION_CHANGED, f"n::Box<{row}>", None)
    restated = finding(K.TYPE_FIELD_REMOVED, pattern + member, None)
    kept = defer_to_pattern_rows([own, restated], side, _patterns({}))
    assert kept == ([own] if one_finding else [own, restated])


@pytest.mark.parametrize("scope", ["Box<int>", "Box<type-parameter-0-0>"])
@pytest.mark.parametrize("verdict", [None, Verdict.API_BREAK])
def test_retyped_field_in_an_instance_keeps_its_proven_conversion_loss(
    scope: str, verdict: Verdict | None
) -> None:
    row = "template-class n::Box::Inner"
    old = rows('[[], [["m", "Mode"]]]', row)
    new = rows('[[], [["m", "int"]]]', row)
    entity = EntityId((NS, Record(scope)), EntityKind.TYPE, "Inner")
    change = finding(K.ABI_EQUIVALENT_TYPE_CHANGED, "Inner", entity)
    change.field_name = "m"
    change.effective_verdict = verdict
    keep = scope == "Box<int>" and verdict is Verdict.API_BREAK
    assert defer_to_pattern_rows([change], old, new) == ([change] if keep else [])
