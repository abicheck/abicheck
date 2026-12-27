# SPDX-License-Identifier: Apache-2.0
"""An enum whose enumerators nobody listed never reads as one that lost them.

``tests/test_dwarf_opaque_enum.py`` builds the same states with GCC and Clang.
"""

from __future__ import annotations

import json
from itertools import product

import pytest

from abicheck.checker import compare
from abicheck.model.entities import EnumMember, EnumType
from abicheck.model.snapshot import AbiSnapshot
from abicheck.serialization import snapshot_from_dict, snapshot_to_json
from abicheck.storage.record_extension_values import UNLISTED_ENUMS

#: What one side knows: its enumerators, or None when it saw a declaration only.
_STATES: tuple[tuple[str, ...] | None, ...] = (("A", "B"), ("A",), (), None)


def _side(names: tuple[str, ...] | None, stored: bool) -> AbiSnapshot:
    enum = EnumType(
        "E",
        [EnumMember(n, i) for i, n in enumerate(names or ())],
        enumerators_unseen=True if names is None else None,
    )
    snapshot = AbiSnapshot(library="lib.so", version="1", enums=[enum])
    if not stored:
        return snapshot
    return snapshot_from_dict(json.loads(snapshot_to_json(snapshot)))


@pytest.mark.parametrize("stored", list(product([False, True], repeat=2)))
@pytest.mark.parametrize(("old", "new"), list(product(_STATES, repeat=2)))
def test_only_two_listed_sides_are_compared(old, new, stored) -> None:
    changes = compare(_side(old, stored[0]), _side(new, stored[1])).changes
    removed = {c.kind.value for c in changes if "enum_member_removed" in c.kind.value}
    unverified = [c for c in changes if c.kind.value == "layout_unverifiable"]
    if old is None or new is None:
        assert not removed
        assert bool(unverified) is (new is None and bool(old))
        assert all("only declares the type" in c.description for c in unverified)
    else:
        assert bool(removed) is bool(set(old) - set(new))
        assert not unverified


@pytest.mark.parametrize("value", [["E"], {"E": False}, {"E": 1}, {1: True}, "E"])
def test_a_malformed_fact_is_refused(value: object) -> None:
    with pytest.raises(TypeError):
        UNLISTED_ENUMS.decode(value)


def test_a_repeated_name_stays_unlisted_and_false_is_not_stored() -> None:
    enums = [EnumType("E", enumerators_unseen=True) for _ in range(2)]
    enums += [EnumType("F", [EnumMember("A", 0)], enumerators_unseen=False)]
    snapshot = AbiSnapshot(library="lib.so", version="1", enums=enums)
    stored = snapshot_from_dict(json.loads(snapshot_to_json(snapshot)))
    got = [(e.name, bool(e.enumerators_unseen)) for e in stored.declarations.enums]
    assert got == [("E", True), ("E", True), ("F", False)]
