# SPDX-License-Identifier: Apache-2.0
"""Check SysV result-pointer pressure and mixed-aggregate rollback."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_vector_sret import (
    REPRESENTATIVES,
    TRANSITIONS,
    case_name,
    placement,
    representative,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_vector_sret import replay


def _table() -> list[list[str]]:
    path = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_vector_sret.csv"
    with path.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_vector_sret_matches_lean() -> None:
    table = _table()
    assert len(table) == len(TRANSITIONS) == 12
    assert len({row[1] for row in table}) == len(REPRESENTATIVES) == 7
    for row, (mode, old, new) in zip(table, TRANSITIONS, strict=True):
        old_places = placement(mode, old)
        new_places = placement(mode, new)
        vector_changed = old_places[2] != new_places[2]
        assert row == [
            case_name(mode, old, new),
            case_name(*representative(mode, old, new)),
            str(old_places[0] == "sret").lower(),
            str(old_places[1] == "stack").lower(),
            str(old_places[2] == "ymm7").lower(),
            str(new_places[0] == "sret").lower(),
            str(new_places[1] == "stack").lower(),
            str(new_places[2] == "ymm7").lower(),
            str(old != new).lower(),
            str(vector_changed).lower(),
            str(14 if vector_changed else 13 if old != new else 0),
            *(["97", "133"] if old == new else ["97"]),
        ]


@pytest.mark.integration
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64 and Clang",
)
def test_sysv_cxx_vector_sret_l2_and_frozen_clients(tmp_path: Path) -> None:
    report = replay(tmp_path / "sret")
    rows = report["rows"]
    assert len(rows) == 12
    for (
        name,
        rep,
        old_sret,
        old_stack,
        old_vector,
        new_sret,
        new_stack,
        new_vector,
        result_changed,
        vector_changed,
        slot,
        *native,
    ) in _table():
        row = rows[name]
        assert report["representatives"][name] == rep
        assert row == rows[rep]
        assert row["result"] == tuple(
            "sret" if bit == "true" else "rax" for bit in (old_sret, new_sret)
        )
        assert row["prefix"] == tuple(
            "stack" if bit == "true" else "gpr+sse" for bit in (old_stack, new_stack)
        )
        assert row["vector"] == tuple(
            "ymm7" if bit == "true" else "stack" for bit in (old_vector, new_vector)
        )
        assert row["native"] == (
            tuple(map(int, native)) if report["native_executed"] else None
        )
        assert row["L2"]["verdict"] == (
            "BREAKING" if result_changed == "true" else "NO_CHANGE"
        )
        changes = row["L2"]["diagnostics"]
        result = [d for d in changes if d["kind"] == "struct_return_convention_changed"]
        assert [d["symbol"] for d in result] == (
            ["Result"] if result_changed == "true" else []
        )
        arguments = [d for d in changes if d["kind"] == "calling_convention_changed"]
        assert len(arguments) == int(slot != "0")
        if arguments:
            assert arguments[0]["symbol"] == "measure"
            assert f"parameter {slot} " in arguments[0]["description"]
        assert (slot == "14") == (vector_changed == "true")

    (tmp_path / "sysv-cxx-vector-sret-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
