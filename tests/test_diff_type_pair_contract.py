"""Field-level contract of ``diff_types._diff_type_pair``'s own emissions.

The neighbouring tests check *which* kinds fire; these pin the values the
pair diff itself writes, so a dropped or altered field is caught (mutation
gate on the functions this branch changed).
"""

from __future__ import annotations

import json

import pytest

from abicheck.checker import ChangeKind, compare
from abicheck.model import AbiSnapshot, Fact, RecordType, TypeField
from abicheck.model.entities import (
    DirectBase,
    EmbeddedAggregate,
    EmbeddedAggregateMember,
)
from abicheck.model.identity import EntityId, EntityKind, Namespace


def _eid(leaf: str) -> EntityId:
    return EntityId(scope=(Namespace("n"),), kind=EntityKind.TYPE, leaf_name=leaf)


def _snap(*types: RecordType) -> AbiSnapshot:
    return AbiSnapshot(library="libt.so.1", version="1", types=list(types))


def _record(name: str = "Ctx", **kwargs) -> RecordType:
    return RecordType(name=name, kind="struct", size_bits=64, **kwargs)


def _opaque_changes(old: RecordType, new: RecordType):
    result = compare(_snap(old), _snap(new))
    return [c for c in result.changes if c.kind is ChangeKind.TYPE_BECAME_OPAQUE]


def test_became_opaque_records_name_values_and_old_identity() -> None:
    old_id, new_id = _eid("Old"), _eid("New")
    [change] = _opaque_changes(
        _record(is_opaque=False, entity_id=old_id),
        _record(is_opaque=True, entity_id=new_id),
    )
    assert change.symbol == "Ctx"
    assert "Ctx" in change.description
    assert change.old_value == "complete"
    assert change.new_value == "opaque"
    assert change.entity_id == old_id


def test_became_opaque_falls_back_to_new_identity() -> None:
    new_id = _eid("New")
    [change] = _opaque_changes(
        _record(is_opaque=False), _record(is_opaque=True, entity_id=new_id)
    )
    assert change.entity_id == new_id


def _aggregate(member_type: str) -> dict[str, EmbeddedAggregate]:
    return {
        "u": EmbeddedAggregate(
            kind="struct",
            members=(EmbeddedAggregateMember("x", member_type, None),),
        )
    }


def test_embedded_aggregate_change_names_the_record() -> None:
    result = compare(
        _snap(_record(embedded_aggregates=_aggregate("int"))),
        _snap(_record(embedded_aggregates=_aggregate("double"))),
    )
    [change] = [
        c
        for c in result.changes
        if c.kind is ChangeKind.TYPE_FIELD_TYPE_CHANGED and c.field_name == "u.x"
    ]
    assert change.symbol == "Ctx"
    assert (change.old_value, change.new_value) == ("int", "double")


@pytest.mark.parametrize(("home", "moved"), [("n::v1", False), ("n::v2", True)])
def test_a_base_is_compared_by_the_namespace_that_holds_it(
    home: str, moved: bool
) -> None:
    """The new side spells the base without its inline namespace."""

    def side(base: str, space: str) -> AbiSnapshot:
        snapshot = _snap(
            _record(
                bases=[base],
                cxx_direct_bases_fact=Fact.present(
                    (DirectBase(base, False, "public"),)
                ),
            )
        )
        snapshot.cxx_source_names = {
            f"inline-namespace {space}": "",
            f"inline-namespace-types {space}": json.dumps(["Base"]),
        }
        return snapshot

    result = compare(side("n::v1::Base", "n::v1"), side("n::Base", home))
    assert (ChangeKind.TYPE_BASE_CHANGED in {c.kind for c in result.changes}) is moved


@pytest.mark.parametrize(("language", "private"), [("c", True), ("cpp", False)])
def test_only_c_lets_a_reserved_member_grow_into_the_tail(
    language: str, private: bool
) -> None:
    """A derived C++ class may keep a member in the padding of its base."""

    def side(name: str, kind: str) -> AbiSnapshot:
        fields = [
            TypeField(name="kept", type="long[3]", offset_bits=0),
            TypeField(name=name, type=kind, offset_bits=192),
        ]
        record = RecordType(
            name="Ctx", kind="struct", size_bits=256, alignment_bits=64, fields=fields
        )
        snapshot = _snap(record)
        snapshot.language_profile = language
        return snapshot

    result = compare(side("reserved", "int"), side("value", "long"))
    kinds = {c.kind for c in result.changes}
    assert (ChangeKind.USED_RESERVED_FIELD in kinds) is private, kinds
