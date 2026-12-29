# SPDX-License-Identifier: Apache-2.0
"""Compare C++ versioned bindings against the dynamic loader and Lean."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_elf_versions import (
    VERSIONS,
    case_name,
    cases,
    representative,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_elf_versions import replay


def _table() -> list[list[str]]:
    path = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_elf_versions.csv"
    with path.open() as stream:
        return list(csv.reader(stream))


def test_cxx_elf_version_schedule_matches_lean() -> None:
    assert _table() == [
        [
            case_name(old, new),
            case_name(*representative(old, new)),
            str(old.outcome(old.default)[1]),
            *(
                str(item)
                for version in (*VERSIONS, new.default)
                for item in new.outcome(version)
            ),
        ]
        for old, new in cases()
    ]


@pytest.mark.integration
@pytest.mark.parametrize("audit", (True, False), ids=("full", "compact"))
@pytest.mark.skipif(
    not native_glibc_version() or not all(which(t) for t in ("g++", "readelf")),
    reason="requires glibc SysV AMD64, GCC and GNU readelf",
)
def test_cxx_frozen_elf_version_bindings(tmp_path: Path, audit: bool) -> None:
    output = tmp_path / "versions"
    rows = replay(output, audit=audit)
    if audit:
        (tmp_path / "elf-symbol-versions-g++.json").write_text(
            json.dumps(rows, indent=2) + "\n", encoding="utf-8"
        )
    assert len(rows) == 12
    assert len(list(output.glob("compare-*"))) == (12 if audit else 7)
    assert (output / "sectionless").is_dir() == audit
    for name, canonical, old_default, k1, a1, k2, a2, lk, value in _table():
        row = rows[name]
        missing = {k1, k2} - {"value"}
        assert lk == "value"
        assert row["linked"] == ((k1, int(a1)), (k2, int(a2)))
        assert row["default"] == int(value)
        assert row["old_default"] == int(old_default)
        assert row["comparison_case"] == (name if audit else canonical)
        assert row["diagnostics"] == rows[canonical]["diagnostics"]
        assert row["l0"] == ("BREAKING" if missing else "UNCONFIRMED")
        assert any(
            f["kind"] == "symbol_version_node_removed" for f in row["diagnostics"]
        ) == ("missing-node" in missing)
