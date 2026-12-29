# SPDX-License-Identifier: Apache-2.0
"""Check option-aware L2 against Clang vector calls, results and frozen clients."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_wide_vector import (
    REPRESENTATIVES,
    TRANSITIONS,
    broken,
    case_name,
    representative,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_wide_vector import replay


def _table() -> list[list[str]]:
    fixture = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_wide_vector.csv"
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_wide_vector_matches_lean() -> None:
    table = _table()
    assert table == [
        [
            case_name(old, new),
            case_name(*representative(old, new)),
            str(old != "base").lower(),
            str(new != "base").lower(),
            str(old != "base").lower(),
            str(new != "base").lower(),
            str(old != "base").lower(),
            str(new != "base").lower(),
            "false",
            "false",
            "true",
            "false",
            "false",
            "false",
            str(old != "base").lower(),
            str(new != "base").lower(),
            str((1 if old == "base" else 2) if broken(old, new) else 0),
            *(
                ["81", "73", "16", "132"]
                if broken(old, new)
                else ["81", "73", "16", "132", "45", "37", "15", "133"]
            ),
        ]
        for old, new in TRANSITIONS
    ]
    assert len(table) == 9
    assert len({rep for _, rep, *_ in table}) == len(REPRESENTATIVES) == 4


@pytest.mark.integration
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64 and Clang",
)
def test_sysv_cxx_wide_vector_l2_and_frozen_clients(tmp_path: Path) -> None:
    report = replay(tmp_path / "wide-vector")
    rows = report["rows"]
    assert len(rows) == 9
    for (
        name,
        rep,
        old_register,
        new_register,
        old_result,
        new_result,
        old_last,
        new_last,
        old_exhausted,
        new_exhausted,
        mixed_fits,
        old_fit,
        new_fit,
        rollback_fits,
        old_rollback,
        new_rollback,
        diagnostic,
        *native,
    ) in _table():
        row = rows[name]
        assert report["representatives"][name] == rep
        assert row == rows[rep]
        assert row["direct_registers"] == (
            old_register == "true",
            new_register == "true",
        )
        assert row["result_registers"] == (old_result == "true", new_result == "true")
        assert row["last_argument_locations"] == tuple(
            "ymm7" if register == "true" else "stack"
            for register in (old_last, new_last)
        )
        assert row["exhausted_argument_locations"] == tuple(
            "ymm7" if register == "true" else "stack"
            for register in (old_exhausted, new_exhausted)
        )
        for key, fits, before, after in (
            ("mixed_fit_locations", mixed_fits, old_fit, new_fit),
            ("mixed_rollback_locations", rollback_fits, old_rollback, new_rollback),
        ):
            assert row[key] == tuple(
                (
                    "gpr+sse" if fits == "true" else "stack",
                    "ymm7" if vector == "true" else "stack",
                )
                for vector in (before, after)
            )
        assert row["L2_default"] == "NO_CHANGE"
        changes = row["L2_with_options"]["diagnostics"]
        assert row["compatible"] == (diagnostic == "0")
        if diagnostic == "0":
            assert not changes
        else:
            assert sorted((change["kind"], change["symbol"]) for change in changes) == [
                ("calling_convention_changed", "give_direct"),
                ("calling_convention_changed", "take_direct"),
                ("calling_convention_changed", "take_last"),
                ("calling_convention_changed", "take_mixed_rollback"),
            ]
            transports = {
                d["symbol"]: (d["old_value"], d["new_value"]) for d in changes
            }
            arguments = ("stack", "256-bit vector register")
            results = ("hidden result pointer", "256-bit vector registers")
            assert transports == {
                "take_direct": arguments if diagnostic == "1" else arguments[::-1],
                "take_last": arguments if diagnostic == "1" else arguments[::-1],
                "take_mixed_rollback": arguments
                if diagnostic == "1"
                else arguments[::-1],
                "give_direct": results if diagnostic == "1" else results[::-1],
            }
        assert row["native"] == (
            tuple(map(int, native)) if report["native_executed"] else None
        )

    (tmp_path / "sysv-cxx-wide-vector-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
