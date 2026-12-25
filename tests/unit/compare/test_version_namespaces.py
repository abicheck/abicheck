# SPDX-License-Identifier: Apache-2.0
"""Which old type a new one stands for, when only its namespaces differ."""

from __future__ import annotations

import itertools
import json

import pytest

from abicheck.compare.same_type_slots import ResolvedSlots
from abicheck.compare.type_map_pair import Side, TypeMap, TypeMapPair
from abicheck.model import AbiSnapshot, RecordType, source_name_table as keys
from abicheck.model.identity import (
    EntityId,
    EntityKind,
    InlineNamespace,
    Namespace,
)

#: Written scope -> what a caller has to write for a type ``S`` in it, worked
#: out by hand. ``!`` marks an inline namespace.
SCOPES = {
    (): "S",
    ("!v1",): "S",
    ("!abi",): "S",
    ("a",): "a::S",
    ("a", "!v1"): "a::S",
    ("a", "!v2"): "a::S",
    ("a", "!abi"): "a::S",
    ("b",): "b::S",
    ("b", "!abi"): "b::S",
    ("a", "detail"): "a::detail::S",
}


def _record(scope: tuple[str, ...], *, placed: bool = True) -> RecordType:
    names = [*(part.lstrip("!") for part in scope), "S"]
    segments = tuple(
        InlineNamespace(part[1:]) if part.startswith("!") else Namespace(part)
        for part in scope
    )
    return RecordType(
        name="S",
        kind="struct",
        qualified_name="::".join(names) if scope else None,
        entity_id=EntityId(segments, EntityKind.TYPE, "S") if placed else None,
    )


@pytest.mark.parametrize(
    ("before", "after"), list(itertools.product(SCOPES, repeat=2)), ids=str
)
def test_types_pair_where_a_caller_writes_one_name(
    before: tuple[str, ...], after: tuple[str, ...]
) -> None:
    old, new = _record(before), _record(after)
    pair = TypeMapPair(old=TypeMap([old]), new=TypeMap([new]))
    same = SCOPES[before] == SCOPES[after]
    assert (pair.counterpart(Side.OLD, old) is new) == same
    assert (pair.counterpart(Side.NEW, new) is old) == same


@pytest.mark.parametrize("scope", [s for s in SCOPES if s], ids=str)
def test_a_type_without_a_recorded_scope_still_pairs(scope: tuple[str, ...]) -> None:
    """An older snapshot keeps the bare name only, which proves no move."""
    old, new = _record((), placed=False), _record(scope)
    pair = TypeMapPair(old=TypeMap([old]), new=TypeMap([new]))
    assert pair.counterpart(Side.OLD, old) is new
    assert pair.counterpart(Side.NEW, new) is old


def test_two_versions_leave_no_single_counterpart() -> None:
    old = _record(("a",))
    versions = [_record(("a", "!abi")), _record(("a", "!cur"))]
    pair = TypeMapPair(old=TypeMap([old]), new=TypeMap(versions))
    assert pair.counterpart(Side.OLD, old) is None


def _snapshot(text: str, inline: dict[str, list[str]]) -> AbiSnapshot:
    rows = {f"{keys.INLINE_NAMESPACE}{n}": json.dumps(t) for n, t in inline.items()}
    return AbiSnapshot(
        library="lib.so",
        version="1",
        cxx_source_names=rows,
        resolved_slot_types={"return\tf": text},
    )


@pytest.mark.parametrize("shape", ["{}", "{} const*", "a::V<{}>", "{}<int>"])
@pytest.mark.parametrize(
    ("old", "new", "same"),
    [
        # CastXML leaves an inline namespace out of the resolved text.
        (("a::S", {"a::v1": ["S"]}), ("a::S", {"a::v2": ["S"]}), False),
        (("a::S", {"a::v1": ["S"]}), ("a::S", {"a::v1": ["S"]}), True),
        (("a::S", {}), ("a::S", {"a::v1": ["S"]}), True),
        (("a::S", {"a::v1": ["S"]}), ("a::v1::S", {}), True),
        (("a::S", {"a::v1": ["S"]}), ("a::v1::S", {"a::v2": ["S"]}), True),
        (("a::v1::S", {}), ("a::S", {"a::v1": ["S"]}), True),
        (("a::v1::S", {}), ("a::S", {"a::v2": ["S"]}), False),
        # clang writes the namespace out.
        (("a::v1::S", {"a::v1": ["S"]}), ("a::v2::S", {"a::v2": ["S"]}), False),
        (("a::S", {}), ("a::v1::S", {"a::v1": ["S"]}), True),
        # An older snapshot does not say what the namespace declares.
        (("a::S", {"a::v1": []}), ("a::S", {"a::v2": []}), True),
    ],
)
def test_a_replaced_version_is_another_type(
    old: tuple[str, dict[str, list[str]]],
    new: tuple[str, dict[str, list[str]]],
    same: bool,
    shape: str,
) -> None:
    slots = ResolvedSlots(
        *(_snapshot(shape.format(text), inline) for text, inline in (old, new))
    )
    changed = slots.resolved_change(("return", "f"), "a::S", "a::S")
    assert (changed is None) == same, changed
    if changed is not None:
        assert changed[0] != changed[1]
