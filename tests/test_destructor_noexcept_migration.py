# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""An older snapshot's destructor specification is unknown, not "may throw".

Bug class ``storage.stored_default_read_as_observed_after_reader_learned_it``:
header readers stored a destructor without an exception specification as
``is_noexcept=False`` and later as the deduced ``True``, inside one extractor
generation. A stored baseline then reported "noexcept added" for a destructor
nobody touched.
"""

from __future__ import annotations

import itertools
import json

import pytest

from abicheck.checker import compare
from abicheck.model import AbiSnapshot, FactStatus, Function
from abicheck.serialization import snapshot_from_dict, snapshot_to_json
from abicheck.storage.destructor_noexcept_migration import migrate_destructor_noexcept

_NAMES = {"special-members W": '{"destroy": "declared"}'}
_NOEXCEPT_KINDS = {
    "func_noexcept_added",
    "func_noexcept_removed",
    "func_virtual_noexcept_added",
}


def _snapshot(
    producer: str, noexcept: bool, names: dict[str, str] | None
) -> AbiSnapshot:
    return AbiSnapshot(
        library="libw.so",
        version="1",
        from_headers=True,
        ast_producer=producer,
        cxx_source_names=names,
        functions=[
            Function(
                name=name,
                mangled=mangled,
                return_type="void",
                is_noexcept=noexcept,
                is_virtual=virtual,
            )
            for name, mangled, virtual in (
                ("~W", "_ZN1WD1Ev", False),
                ("ns::V::~V", "_ZN2ns1VD1Ev", True),
                ("run", "_ZN1W3runEv", False),
            )
        ],
    )


def _reloaded(snap: AbiSnapshot) -> AbiSnapshot:
    return snapshot_from_dict(json.loads(snapshot_to_json(snap)))


def _states(snap: AbiSnapshot) -> dict[str, object]:
    return {
        f.name: f.is_noexcept
        if f.is_noexcept_fact.status is FactStatus.PRESENT
        else "unknown"
        for f in snap.declarations.functions
    }


@pytest.mark.parametrize(
    ("producer", "noexcept", "names"),
    list(
        itertools.product(
            ("clang", "hybrid", "castxml", "gcc"), (False, True), (None, _NAMES)
        )
    ),
)
def test_only_an_undeduced_false_destructor_becomes_unknown(
    producer: str, noexcept: bool, names: dict[str, str] | None
) -> None:
    loaded = _reloaded(_snapshot(producer, noexcept, names))
    stale = names is None and not noexcept and producer != "gcc"
    destructor = "unknown" if stale else noexcept
    assert _states(loaded) == {
        "~W": destructor,
        "ns::V::~V": destructor,
        "run": noexcept,
    }
    assert any("destructor noexcept" in n for n in loaded.load_notices) is stale
    # Saving the migrated snapshot again keeps what the load established, and
    # says so again: a reader of the saved copy is told the same.
    again = _reloaded(loaded)
    assert _states(again) == _states(loaded)
    assert again.load_notices == loaded.load_notices


@pytest.mark.parametrize("producer", ["clang", "hybrid", "castxml"])
@pytest.mark.parametrize("names", [None, _NAMES])
def test_a_stored_baseline_reports_only_what_it_observed(
    producer: str, names: dict[str, str] | None
) -> None:
    old = _reloaded(_snapshot(producer, False, names))
    new = _reloaded(_snapshot(producer, True, _NAMES))
    reported = {
        c.symbol for c in compare(old, new).changes if c.kind.value in _NOEXCEPT_KINDS
    }
    # ``run`` is no destructor, so its change is always seen.
    everything = {"_ZN1W3runEv", "_ZN1WD1Ev", "_ZN2ns1VD1Ev"}
    assert reported == ({"_ZN1W3runEv"} if names is None else everything)


@pytest.mark.parametrize("producer", ["clang", "hybrid", "castxml"])
@pytest.mark.parametrize(
    ("generation", "stale"), [(149, True), (150, True), (151, False), (400, False)]
)
def test_a_later_generation_always_states_the_specification(
    producer: str, generation: int, stale: bool
) -> None:
    """A dump that names no public header has no source names in any generation."""
    document = {
        "ast_producer": producer,
        "functions": [{"name": "~W", "is_noexcept": False}],
    }
    read, notices = migrate_destructor_noexcept(document, generation, None)
    assert read["functions"][0]["is_noexcept"] is (None if stale else False)
    assert bool(notices) is stale
