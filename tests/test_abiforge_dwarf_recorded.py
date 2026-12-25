# SPDX-License-Identifier: Apache-2.0
"""Recorded cells of the DWARF catalog, judged without a compiler.

``test_abiforge_dwarf_catalog.py`` builds its cells with the installed
compilers. These were written by GCC and Clang for ELF, PE and Mach-O and are
read on every host, so each reader is exercised by the unit lane too. The
expected findings are the catalog's language facts, not a stored answer.
"""

from __future__ import annotations

import io
import json
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from abiforge.model.dwarf_catalog import CONSTRUCTS
from abiforge.run import dwarf_catalog, dwarf_recorded

RECORDED = Path(__file__).parent / "fixtures" / "dwarf_recorded"


def test_every_listed_cell_is_recorded() -> None:
    assert {p.name for p in RECORDED.iterdir()} == {
        dwarf_recorded.archive_name(cell) for cell in dwarf_recorded.CELLS
    }


@pytest.mark.parametrize("cell", dwarf_recorded.CELLS)
def test_a_recorded_cell_reports_each_edit_and_nothing_else(
    tmp_path: Path, cell: str
) -> None:
    result = dwarf_recorded.judge(
        RECORDED / dwarf_recorded.archive_name(cell), tmp_path
    )
    assert result.passed, json.dumps(result.as_dict(), indent=1)
    assert result.checked > 100


def test_a_recording_of_other_sources_is_stale(tmp_path: Path) -> None:
    manifest = json.dumps(
        {"cell": "gcc13/dwarf5", "constructs": ["bitfield_width"], "sources": "0"}
    ).encode()
    archive = tmp_path / "stale.tar.xz"
    with tarfile.open(archive, "w:xz") as packed:
        entry = tarfile.TarInfo("cell.json")
        entry.size = len(manifest)
        packed.addfile(entry, io.BytesIO(manifest))
    result = dwarf_recorded.judge(archive, tmp_path / "work")
    assert (result.status, result.passed) == ("stale", False)


@pytest.mark.parametrize("attempts", [1, 2, 11])
def test_a_new_recording_holds_the_judged_attempt(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, attempts: int
) -> None:
    left_out = CONSTRUCTS[0].name

    def run_cell(tc: object, encoding: object, constructs: object, work: Path):
        for attempt in range(attempts):
            for side in ("old", "new", "ref"):
                home = work / str(attempt) / side
                home.mkdir(parents=True)
                (home / dwarf_catalog.LIBRARY).write_text(f"{attempt} {side}")
        return dwarf_catalog.CellResult(
            "gcc13", "dwarf5", checked=len(CONSTRUCTS), unsupported=[left_out]
        )

    def judge_cell(result, encoding, usable, work: Path):
        read = [
            (work / side / dwarf_catalog.LIBRARY).read_text()
            for side in ("old", "new", "ref")
        ]
        assert read == [f"{attempts - 1} {side}" for side in ("old", "new", "ref")]
        return result

    tc = SimpleNamespace(id="gcc13")
    monkeypatch.setattr(dwarf_recorded.toolchains, "build_toolchains", lambda: [tc])
    monkeypatch.setattr(dwarf_catalog, "cross_toolchains", lambda: [])
    monkeypatch.setattr(dwarf_catalog, "run_cell", run_cell)
    monkeypatch.setattr(dwarf_catalog, "judge_cell", judge_cell)
    dwarf_recorded.record("gcc13/dwarf5", tmp_path)
    archive = tmp_path / dwarf_recorded.archive_name("gcc13/dwarf5")
    replayed = dwarf_recorded.judge(archive, tmp_path / "work")
    assert (replayed.status, replayed.unsupported) == ("ok", [left_out])


def test_a_cell_of_each_kind_of_producer_can_be_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The recorder finds every producer the catalog itself runs."""
    kinds = {
        "host1": (dwarf_recorded.toolchains, "build_toolchains"),
        "cross1": (dwarf_catalog, "cross_toolchains"),
        "icx1": (dwarf_catalog, "intel_toolchains"),
    }
    for name, (module, finder) in kinds.items():
        found = [SimpleNamespace(id=name)]
        monkeypatch.setattr(module, finder, lambda found=found: found)
    asked: list[str] = []

    def run_cell(tc: SimpleNamespace, *_: object) -> SimpleNamespace:
        asked.append(tc.id)
        return SimpleNamespace(passed=False, as_dict=dict)

    monkeypatch.setattr(dwarf_catalog, "run_cell", run_cell)
    for name in kinds:
        with pytest.raises(ValueError, match=name):
            dwarf_recorded.record(f"{name}/dwarf5", tmp_path)
    assert asked == list(kinds)
