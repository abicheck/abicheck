# SPDX-License-Identifier: Apache-2.0
"""``abicheck.dwarf_vector_places`` survives a save, and a reader that does not
know it still reads the value-ABI traits it compares whole."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from abicheck.checker import compare
from abicheck.errors import SnapshotError
from abicheck.model import AbiSnapshot, Function
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.dwarf_facts import AdvancedDwarfMetadata
from abicheck.serialization import load_snapshot, save_snapshot
from abicheck.storage.extension_fact_catalog import DWARF_VECTOR_PLACES

_PLACES = {"f": "ret@vector:register|p10@vector:unknown", "g": "p0@vector:memory"}


def _snap(places: dict[str, str]) -> AbiSnapshot:
    snap = AbiSnapshot(library="l.so", version="1")
    snap.declarations.functions = [
        Function(name=name, mangled=name, return_type="void") for name in "fg"
    ]
    snap.declarations.debug_advanced = AdvancedDwarfMetadata(
        has_dwarf=True,
        target_arch="x64",
        value_abi_traits={"f": "ret:trivial"},
        vector_places=dict(places),
    )
    return snap


def _advanced(snap: AbiSnapshot) -> AdvancedDwarfMetadata:
    assert snap.declarations.debug_advanced is not None
    return snap.declarations.debug_advanced


def _stored_traits(node: object) -> list[object]:
    """Every ``value_abi_traits`` and ``vector_places`` field in a document."""
    if isinstance(node, dict):
        own = [node[k] for k in ("value_abi_traits", "vector_places") if k in node]
        return own + [t for v in node.values() for t in _stored_traits(v)]
    if isinstance(node, list):
        return [t for v in node for t in _stored_traits(v)]
    return []


def test_an_older_reader_finds_the_traits_it_knows(tmp_path: Path) -> None:
    save_snapshot(_snap(_PLACES), tmp_path / "s.json")
    text = (tmp_path / "s.json").read_text(encoding="utf-8")
    assert _stored_traits(json.loads(text)) == [{"f": "ret:trivial"}]
    assert text.count(DWARF_VECTOR_PLACES.name) == 1  # optional: no reader refuses


@pytest.mark.parametrize("places", [_PLACES, {}])
def test_the_places_survive_a_save(places: dict[str, str], tmp_path: Path) -> None:
    save_snapshot(_snap(places), tmp_path / "s.json")
    loaded = load_snapshot(tmp_path / "s.json")
    assert _advanced(loaded).vector_places == places
    assert _advanced(loaded).value_abi_traits == {"f": "ret:trivial"}
    _advanced(loaded).vector_places = {}
    save_snapshot(loaded, tmp_path / "t.json")
    assert DWARF_VECTOR_PLACES.name not in (tmp_path / "t.json").read_text("utf-8")


@pytest.mark.parametrize("stored", [(False, False), (True, False), (False, True)])
@pytest.mark.parametrize(
    ("after", "moved"),
    [
        ({"g": "p0@vector:register"}, True),
        ({"g": "p0@vector:memory"}, False),
        ({"g": "p0@vector:unknown"}, False),
        ({}, False),  # another version read this side
    ],
)
def test_a_moved_vector_is_reported_live_and_stored(
    after: dict[str, str], moved: bool, stored: tuple[bool, bool], tmp_path: Path
) -> None:
    sides = [_snap({"g": "p0@vector:memory"}), _snap(after)]
    for at, save in enumerate(stored):
        if save:
            save_snapshot(sides[at], tmp_path / "s.json")
            sides[at] = load_snapshot(tmp_path / "s.json")
    kinds = [c.kind for c in compare(*sides).changes]
    assert kinds == ([ChangeKind.VALUE_ABI_TRAIT_CHANGED] if moved else [])


@pytest.mark.parametrize("bad", [["f"], {"f": "p0:trivial"}, {"f": ""}, {"f": 1}])
def test_a_value_that_is_no_place_is_refused(bad: object, tmp_path: Path) -> None:
    save_snapshot(_snap(_PLACES), tmp_path / "s.json")
    text = (tmp_path / "s.json").read_text(encoding="utf-8")
    document = json.loads(text)

    def spoil(node: object) -> int:
        if isinstance(node, dict):
            hit = DWARF_VECTOR_PLACES.name in node
            if hit:
                node[DWARF_VECTOR_PLACES.name] = bad
            return hit + sum(spoil(v) for v in node.values())
        return sum(spoil(v) for v in node) if isinstance(node, list) else 0

    assert spoil(document) == 1
    (tmp_path / "s.json").write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(SnapshotError):
        load_snapshot(tmp_path / "s.json")
