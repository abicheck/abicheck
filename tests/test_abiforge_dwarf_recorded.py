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

import pytest

from abiforge.run import dwarf_recorded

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
