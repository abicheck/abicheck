# SPDX-License-Identifier: Apache-2.0
"""Verify function-local C++ vector argument and return carriers and option-aware L2."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_vector_target_return import (
    PREFIXES,
    REPRESENTATIVES,
    TRANSITIONS,
    argument_carrier,
    carrier,
    case_name,
    representative,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_vector_target_return import replay


def _table() -> list[list[str]]:
    path = (
        Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_vector_target_return.csv"
    )
    with path.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_vector_target_return_matches_lean() -> None:
    table = _table()
    assert len(table) == len(TRANSITIONS) == 12
    assert len({row[1] for row in table}) == len(REPRESENTATIVES) == 5
    for row, (mode, old, new) in zip(table, TRANSITIONS, strict=True):
        old_carrier, new_carrier = carrier(mode, old), carrier(mode, new)
        arguments = [
            (argument_carrier(mode, old, p), argument_carrier(mode, new, p))
            for p in PREFIXES
        ]
        changed = old_carrier != new_carrier or any(a != b for a, b in arguments)
        assert row == [
            case_name(mode, old, new),
            case_name(*representative(mode, old, new)),
            old_carrier,
            new_carrier,
            *(value for pair in arguments for value in pair),
            str(changed).lower(),
            "97",
            "59",
            "90",
            "81",
            *([] if changed else ["9", "23", "44", "51", "96", "91", "45", "66", "73"]),
        ]


@pytest.mark.integration
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64 and Clang",
)
def test_sysv_cxx_vector_target_return_l2_and_frozen_clients(tmp_path: Path) -> None:
    report = replay(tmp_path / "target-return")
    rows = report["rows"]
    assert len(rows) == 12
    for name, rep, old, new, *rest in _table():
        split = 2 * len(PREFIXES)
        arguments = tuple(zip(rest[:split:2], rest[1:split:2], strict=True))
        changed, *native = rest[split:]
        row = rows[name]
        assert report["representatives"][name] == rep
        assert row == rows[rep]
        assert row["carrier"] == (old, new)
        assert row["arguments"] == arguments
        assert row["native"] == (
            tuple(map(int, native)) if report["native_executed"] else None
        )
        findings = row["L2"]["diagnostics"]
        if changed == "false":
            assert row["L2"]["verdict"] == "NO_CHANGE"
            assert not findings
        else:
            assert row["L2"]["verdict"] == "BREAKING"
            assert len(findings) == 9
            assert all(f["kind"] == "calling_convention_changed" for f in findings)
            by_symbol = {f["symbol"]: f for f in findings}
            return_widths = {
                "xmm0+xmm1": "128-bit vector registers",
                "ymm0": "256-bit vector registers",
            }
            argument_widths = {
                "xmm0+xmm1": "pair of 128-bit vector registers",
                "xmm6+xmm7": "pair of 128-bit vector registers",
                "xmm7+stack": "128-bit vector register and stack",
                "ymm0": "256-bit vector register",
                "ymm6": "256-bit vector register",
                "ymm7": "256-bit vector register",
            }
            result = by_symbol.pop("produce")
            assert (result["old_value"], result["new_value"]) == (
                return_widths[old],
                return_widths[new],
            )
            for prefix, (before, after) in zip(PREFIXES, arguments, strict=True):
                if before != after:
                    arg = by_symbol.pop(prefix.symbol)
                    assert (arg["old_value"], arg["new_value"]) == (
                        argument_widths[before.split("/")[0]],
                        argument_widths[after.split("/")[0]],
                    )
                    assert arg["description"] == (
                        f"Wide vector parameter {prefix.argument_index} changed from "
                        f"{arg['old_value']} to {arg['new_value']}"
                    )
            assert not by_symbol

    (tmp_path / "sysv-cxx-vector-target-return-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
