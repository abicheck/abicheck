"""Field-level contract of ``diff_types._diff_type_pair``'s own emissions.

The neighbouring tests check *which* kinds fire; these pin the values the
pair diff itself writes, so a dropped or altered field is caught (mutation
gate on the functions this branch changed).
"""

from __future__ import annotations

from abicheck.checker import ChangeKind, compare
from abicheck.model import AbiSnapshot, RecordType
from abicheck.model.entities import EmbeddedAggregate, EmbeddedAggregateMember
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
