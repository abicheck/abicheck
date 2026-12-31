# SPDX-License-Identifier: Apache-2.0
"""Address identity of writable Mach-O exports survives snapshot replay."""

from pathlib import Path

import pytest

from abicheck.diff_platform import _diff_macho
from abicheck.errors import SnapshotError
from abicheck.macho_metadata import parse_macho_metadata
from abicheck.model import AbiSnapshot
from abicheck.model.availability import FactStatus
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.macho_facts import MachoSymbolType
from abicheck.serialization import load_snapshot, save_snapshot
from abicheck.storage.extension_fact_catalog import MACHO_DATA_EXPORT_GROUPS
from abicheck.storage.extension_facts import read_extension_fact
from abicheck.storage.snapshot_codec import snapshot_evidence_digest
from abicheck.storage.snapshot_encode import snapshot_to_dict
from tests._macho_synthetic import N_EXT, N_SECT, MachoSymbol, write_dylib


def _side(path: Path, start: int, offset: int) -> AbiSnapshot:
    lib = write_dylib(
        path,
        [
            MachoSymbol("_first", N_SECT | N_EXT, n_value=start),
            MachoSymbol("_second", N_SECT | N_EXT, n_value=start + offset),
            MachoSymbol("_end", N_SECT | N_EXT, n_value=start + 8),
            MachoSymbol("_local", N_SECT, n_value=start),
        ],
        sections=[("__DATA", "__data", start, 8)],
    )
    return AbiSnapshot(
        library="lib.dylib",
        version="1",
        platform="macho",
        macho=parse_macho_metadata(lib),
    )


def _reports(old: AbiSnapshot, new: AbiSnapshot) -> list:
    return [
        (c.symbol, c.old_value, c.new_value)
        for c in _diff_macho(old, new)
        if c.kind is ChangeKind.EXPORTED_OBJECT_ALIAS_CHANGED
    ]


def test_split_retained_objects_and_relocated_control(tmp_path: Path) -> None:
    old = _side(tmp_path / "old", 0x1000, 0)
    split = _side(tmp_path / "split", 0x2000, 4)
    moved = _side(tmp_path / "moved", 0x3000, 0)
    assert old.macho and split.macho
    assert old.macho.data_export_groups == (("first", "second"),)
    assert split.macho.data_export_groups == (("first",), ("second",))
    expected = [
        ("first", "first, second", "first"),
        ("second", "first, second", "second"),
    ]
    assert _reports(old, split) == expected
    assert _reports(old, moved) == []
    snapshots = []
    for i, snap in enumerate((old, split, moved)):
        path = tmp_path / f"side{i}.json"
        save_snapshot(snap, path)
        snapshots.append(load_snapshot(path))
    assert _reports(snapshots[0], snapshots[1]) == expected
    assert _reports(snapshots[0], snapshots[2]) == []
    with pytest.raises(SnapshotError, match="save_snapshot"):
        snapshot_to_dict(old)


def test_unmeasured_address_or_reexport_is_not_a_split(tmp_path: Path) -> None:
    old = _side(tmp_path / "old", 0x1000, 0)
    new = _side(tmp_path / "new", 0x2000, 4)
    assert new.macho
    new.macho.export_map["second"].sym_type = MachoSymbolType.REEXPORT
    assert _reports(old, new) == []
    new = _side(tmp_path / "partial", 0x2000, 4)
    assert new.macho
    new.macho.data_export_groups = (("first",),)
    assert _reports(old, new) == []
    new.macho.data_export_groups = None
    assert _reports(old, new) == []
    assert _reports(new, old) == []


def test_absent_groups_remain_unknown_after_replay(tmp_path: Path) -> None:
    legacy = _side(tmp_path / "legacy", 0x1000, 0)
    split = _side(tmp_path / "split", 0x2000, 4)
    assert legacy.macho
    measured = snapshot_evidence_digest(legacy)
    legacy.macho.data_export_groups = None
    absent = snapshot_evidence_digest(legacy)
    assert measured != absent
    path = tmp_path / "legacy.json"
    save_snapshot(legacy, path)
    restored = load_snapshot(path)
    assert restored.macho and restored.macho.data_export_groups is None
    assert (
        read_extension_fact(restored, MACHO_DATA_EXPORT_GROUPS).status
        is FactStatus.NOT_COLLECTED
    )
    assert _reports(restored, split) == _reports(split, restored) == []
