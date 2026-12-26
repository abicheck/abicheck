# SPDX-License-Identifier: Apache-2.0
"""A declaration compared as one definition under two names."""

from __future__ import annotations

import json

import pytest

from abicheck.compare.declaration_equality import renamer, same_function, same_record
from abicheck.model import AbiSnapshot, Function, Param, RecordType, TypeField
from abicheck.serialization import snapshot_from_dict, snapshot_to_json

KEEP = renamer({})
NO_ROWS = (None, None)
FUNCTIONS = [
    Function(name="f", mangled="_Z1fv", return_type="int"),
    Function(
        name="g", mangled="_Z1gi", return_type="S", params=[Param(name="v", type="int")]
    ),
    Function(name="h", mangled="_Z1hv", return_type="void", is_inline=True),
]
RECORDS = [
    RecordType(name="S", kind="struct", size_bits=32),
    RecordType(name="T", kind="struct", fields=[TypeField(name="v", type="int")]),
]


def _stored() -> AbiSnapshot:
    fresh = AbiSnapshot(library="l", version="1", functions=FUNCTIONS, types=RECORDS)
    return snapshot_from_dict(json.loads(snapshot_to_json(fresh)))


@pytest.mark.parametrize("index", range(len(FUNCTIONS)))
def test_a_stored_function_is_the_fresh_one(index: int) -> None:
    """Storage states ``NOT_COLLECTED`` where a new snapshot has no fact."""
    stored = _stored().declarations.functions[index]
    assert same_function(FUNCTIONS[index], stored, NO_ROWS, KEEP, KEEP)
    assert same_function(stored, FUNCTIONS[index], NO_ROWS, KEEP, KEEP)


@pytest.mark.parametrize("index", range(len(RECORDS)))
def test_a_stored_record_is_the_fresh_one(index: int) -> None:
    assert same_record(
        RECORDS[index], _stored().declarations.types[index], KEEP, KEEP, measured=True
    )


def test_another_result_is_still_another_function() -> None:
    changed = Function(name="f", mangled="_Z1fv", return_type="long")
    assert not same_function(
        changed, _stored().declarations.functions[0], NO_ROWS, KEEP, KEEP
    )
