# SPDX-License-Identifier: Apache-2.0
"""Check same-ISA C++ aggregate reclassification and trailing vector transport."""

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
    path = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_vector_prefix.csv"
    with path.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_vector_prefix_matches_lean() -> None:
    table = _table()
    assert len(table) == len(TRANSITIONS) == 12
    assert len({rep for _, rep, *_ in table}) == len(REPRESENTATIVES) == 7
    for row, (mode, old, new) in zip(table, TRANSITIONS, strict=True):
        old_prefix, old_wide = placement(mode, old)
        new_prefix, new_wide = placement(mode, new)
        tail_changed = old_wide != new_wide
        assert row == [
            case_name(mode, old, new),
            case_name(*representative(mode, old, new)),
            str(old_prefix == "stack").lower(),
            str(old_wide == "ymm7").lower(),
            str(new_prefix == "stack").lower(),
            str(new_wide == "ymm7").lower(),
            str(0 if old == new else 1 if new else 2),
            str(tail_changed).lower(),
            str(15 if tail_changed else 14 if old != new else 0),
            *(["97", "32"] if old == new else ["97"]),
        ]


@pytest.mark.integration
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64 and Clang",
)
def test_sysv_cxx_vector_prefix_l2_and_frozen_clients(tmp_path: Path) -> None:
    report = replay(tmp_path / "prefix")
    rows = report["rows"]
    assert len(rows) == 12
    for (
        name,
        rep,
        old_stack,
        old_vector,
        new_stack,
        new_vector,
        field,
        changed,
        slot,
        *native,
    ) in _table():
        row = rows[name]
        assert report["representatives"][name] == rep
        assert row == rows[rep]
        assert row["prefix"] == tuple(
            "stack" if value == "true" else "xmm7" for value in (old_stack, new_stack)
        )
        assert row["vector"] == tuple(
            "ymm7" if value == "true" else "stack" for value in (old_vector, new_vector)
        )
        assert row["native"] == (
            tuple(map(int, native)) if report["native_executed"] else None
        )
        assert row["L2"]["verdict"] == ("NO_CHANGE" if field == "0" else "BREAKING")
        changes = row["L2"]["diagnostics"]
        transport = [
            item for item in changes if item["kind"] == "calling_convention_changed"
        ]
        if slot == "0":
            assert not changes
            continue
        assert len(transport) == 1
        assert transport[0]["symbol"] == "measure"
        assert f"parameter {slot} " in transport[0]["description"]
        assert (slot == "15") == (changed == "true")
        field_findings = {
            (item["kind"], item["symbol"]) for item in changes if item not in transport
        }
        if field == "1":
            assert field_findings == {
                ("type_field_added_compatible", "Prefix"),
                ("layout_build_config_unverified", "Prefix"),
            }
        else:
            assert field_findings == {("type_field_removed", "Prefix")}

    (tmp_path / "sysv-cxx-vector-prefix-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
