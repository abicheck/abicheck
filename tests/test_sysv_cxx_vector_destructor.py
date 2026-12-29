# SPDX-License-Identifier: Apache-2.0
"""Check invisible C++ arguments and their effects on a following vector."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_vector_prefix import (
    REPRESENTATIVES,
    TRANSITIONS,
    case_name,
    placement,
    representative,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_vector_prefix import replay


def _table() -> list[list[str]]:
    path = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_vector_destructor.csv"
    with path.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_vector_destructor_matches_lean() -> None:
    table = _table()
    assert len(table) == len(TRANSITIONS) == 12
    assert len({row[1] for row in table}) == len(REPRESENTATIVES) == 7
    for row, (mode, old, new) in zip(table, TRANSITIONS, strict=True):
        old_prefix, old_vector = placement(mode, old, destructor=True)
        new_prefix, new_vector = placement(mode, new, destructor=True)
        assert row == [
            case_name(mode, old, new, destructor=True),
            case_name(*representative(mode, old, new), destructor=True),
            str(old_prefix == "indirect-stack").lower(),
            str(old_vector == "ymm7").lower(),
            str(new_prefix == "indirect-stack").lower(),
            str(new_vector == "ymm7").lower(),
            str(0 if old == new else 1 if new else 2),
            str(15 if old_vector != new_vector else 0),
            *(["97", "32"] if old == new else ["97"]),
        ]


@pytest.mark.integration
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64 and Clang",
)
def test_sysv_cxx_vector_destructor_l2_and_frozen_clients(tmp_path: Path) -> None:
    report = replay(tmp_path / "destructor-prefix", destructor=True)
    rows = report["rows"]
    assert len(rows) == 12
    for (
        name,
        rep,
        old_indirect,
        old_vector,
        new_indirect,
        new_vector,
        trait,
        slot,
        *native,
    ) in _table():
        row = rows[name]
        assert report["representatives"][name] == rep
        assert row == rows[rep]
        assert row["prefix"] == tuple(
            "indirect-stack" if bit == "true" else "xmm7"
            for bit in (old_indirect, new_indirect)
        )
        assert row["vector"] == tuple(
            "ymm7" if bit == "true" else "stack" for bit in (old_vector, new_vector)
        )
        assert row["native"] == (
            tuple(map(int, native)) if report["native_executed"] else None
        )
        assert row["L2"]["verdict"] == ("NO_CHANGE" if trait == "0" else "BREAKING")
        changes = row["L2"]["diagnostics"]
        transport = [d for d in changes if d["kind"] == "calling_convention_changed"]
        assert len(transport) == (1 if slot == "15" else 0)
        if transport:
            assert transport[0]["symbol"] == "measure"
            assert "Wide vector parameter 15 changed" in transport[0]["description"]
        trait_moves = [
            (d["symbol"], d["old_value"], d["new_value"])
            for d in changes
            if d["kind"] == "value_abi_trait_changed"
        ]
        direction = ("p13:trivial", "p13:nontrivial")
        assert trait_moves == (
            []
            if trait == "0"
            else [("measure", *(direction if trait == "1" else direction[::-1]))]
        )

    (tmp_path / "sysv-cxx-vector-destructor-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
