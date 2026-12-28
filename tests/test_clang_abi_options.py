# SPDX-License-Identifier: Apache-2.0
"""Bind the Python pre-build schedule to Lean and replay real stripped providers."""

from __future__ import annotations

import csv
import os
import platform
from collections import Counter
from pathlib import Path
from shutil import which
from typing import Any

import pytest

from abiforge.model.clang_abi import (
    BASIS,
    FULL,
    HISTORIES,
    PAIRS,
    expected,
    flags,
    mode,
    representative,
    schedule,
)
from abiforge.run.clang_abi import audit
from abiforge.run.clang_abi_limits import classify_failure
from abiforge.run.clang_abi_recovery import replay
from abiforge.run.clang_abi_refusals import replay as replay_refusals
from abiforge.run.clang_abi_verify import (
    _check,
    check_target,
    inventory,
    summarize,
    validate_pair,
    verify,
)

_BY_NAME = {p.name: p for p in PAIRS}


def test_every_history_matches_lean() -> None:
    fixture = Path(__file__).parents[1] / "formal/fixtures/clang_options.csv"
    with fixture.open() as stream:
        table = list(csv.reader(stream))[1:]
    histories = ["".join(str(int(x)) for x in row) for row in HISTORIES]
    assert histories == ["0", "1", "10", "01"]
    assert len(table) == 3 * len(FULL) == 48
    assert len(_BY_NAME) == len(PAIRS) == 16
    assert sum(len(schedule(p, False)) for p in PAIRS) == 69
    assert Counter(map(mode, PAIRS)) == {"simple": 14, "macro": 1, "dual": 1}
    for p in PAIRS:
        entries = [row[1:] for row in table if row[0] == mode(p)]
        projected = set()
        for cell, row in zip(FULL, entries, strict=True):
            target = representative(p, cell)
            assert row == [histories[i] for i in (*cell, *target)]
            assert expected(p, cell) == expected(p, target)
            projected.add(target)
        assert projected == set(schedule(p, False))
        assert projected >= set(BASIS)
        assert len(projected) == {"simple": 4, "macro": 6, "dual": 7}[mode(p)]


def test_profile_counterexamples() -> None:
    macro, dual = _BY_NAME["c-inline"], _BY_NAME["libstdcxx"]
    clean = {"verdict": "NO_CHANGE", "kinds": [], "findings": []}
    for p in (macro, dual):
        assert expected(p, (0, 2)) == expected(p, (0, 0))
        assert representative(p, (0, 2)) != (0, 0)
        with pytest.raises(ValueError, match="refusal"):
            _check(p, (0, 2), clean, default=False)
        assert _check(p, (0, 2), clean, default=True) == "clean-control"
    assert representative(dual, (2, 0)) == (2, 0)
    assert representative(dual, (2, 1)) == (0, 1)
    with pytest.raises(ValueError, match="waiver"):
        _check(dual, (2, 0), clean, default=False)


def test_replay_rejects_missing_and_spurious_evidence() -> None:
    p = _BY_NAME["wide"]
    clean = {"verdict": "NO_CHANGE", "kinds": [], "findings": []}
    rows = {}
    for i, j in FULL:
        findings = [
            [a.kind, a.subject, "BREAKING", None, None, None]
            for a, state in zip(p.axes, representative(p, (i, j)), strict=True)
            if state
        ]
        rows[f"{i}{j}"] = {
            "flags": list(flags(p, (i, j))),
            "witness": list(expected(p, (i, j))),
            "sha256": "a" * 64,
            "matched": {
                "verdict": "BREAKING" if findings else "NO_CHANGE",
                "kinds": sorted(r[0] for r in findings),
                "findings": findings,
            },
            "default": clean,
        }
    data = {
        "rows": rows,
        "released": {"sha256": "b" * 64, "witness": list(expected(p, (0, 0)))},
    }
    assert validate_pair(p, data, full=True)["default"] == {
        "unobserved": 12,
        "clean-control": 4,
    }
    with pytest.raises(ValueError, match="exactly one"):
        _check(p, (1, 1), rows["10"]["matched"], default=False)
    with pytest.raises(ValueError, match="unchanged subject"):
        _check(p, (0, 0), rows["01"]["matched"], default=False)
    for field, bad in (
        ("flags", []),
        ("witness", ["double", "byval"]),
        ("sha256", "c" * 64),
        ("matched", clean),
    ):
        with pytest.raises(ValueError):
            validate_pair(
                p,
                {**data, "rows": {**rows, "33": {**rows["33"], field: bad}}},
                full=True,
            )
    rows.pop("02")
    with pytest.raises(ValueError, match="incomplete"):
        validate_pair(p, data, full=True)


def test_inventory_does_not_credit_diagnostics_or_infer_inverses() -> None:
    inv = inventory(
        {
            k: ["driver"]
            for k in (
                "-fshort-enums",
                "-mavx",
                "-mavx2",
                "-mrtd",
                "-fclang-abi-compat=<version>",
            )
        }
    )
    assert inv["advertised"]["-fclang-abi-compat=3.8"] == "-fclang-abi-compat=<version>"
    assert "-fno-short-enums" in inv["unadvertised"]
    assert "-mrtd" not in inv["advertised"]
    assert "-mavx2" not in inv["advertised"]
    assert classify_failure("-mrtd", "fatal error: input missing") == "unknown"
    for version, target in (
        ("clang version 18.0", "x86_64-pc-linux-gnu"),
        ("clang version 19.1", "aarch64-pc-linux-gnu"),
    ):
        with pytest.raises(ValueError, match="Clang 19"):
            check_target(version, target)


@pytest.mark.abiforge_full
@pytest.mark.integration
@pytest.mark.timeout(2400)
def test_clang_abi_replay(tmp_path: Path) -> None:
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("clang-19", "nm", "readelf")
    ):
        pytest.skip("requires native Clang 19 and binutils on Linux AMD64")

    def run(full: bool) -> dict[str, Any]:
        root = tmp_path / ("reference" if full else "compact")
        root.mkdir()
        report = audit(root, "clang-19", full=full)
        report["summary"] = summarize(report)
        return report

    compact = run(False)
    verify(compact)
    assert compact["summary"]["measured"] == 69
    assert compact["summary"]["matched"] == {
        "targeted": 36,
        "clean-control": 22,
        "refused": 10,
        "waiver": 1,
    }
    # The existing compiler matrix runs the short schedule on PRs.
    if os.environ.get("GITHUB_EVENT_NAME") in ("schedule", "workflow_dispatch"):
        reference = run(True)
        verify(compact, reference=reference)
        work = tmp_path / "database-recovery"
        work.mkdir()
        driver = which("clang-19")
        assert driver is not None
        report = replay(work, driver, reference)
        fixture = Path(__file__).parents[1] / "formal/fixtures/clang_recovery.csv"
        with fixture.open() as stream:
            planned = {
                f"{pair}/{cell}": {outcome: int(count)}
                for pair, cell, outcome, count in csv.reader(stream)
            }
        assert {
            name: row["histories"] for name, row in report["rows"].items()
        } == planned
        assert report["replacements"] == len(planned) == 16
        assert report["recovered_histories"] == {"partial": 8, "unobserved": 56}
        work = tmp_path / "refusal-audit"
        work.mkdir()
        report = replay_refusals(work, driver, reference)
        fixture = fixture.with_name("clang_refusals.csv")
        with fixture.open() as stream:
            refused = {
                f"{pair}/{cell}": (int(count), outcome)
                for pair, cell, count, outcome in csv.reader(stream)
            }
        assert {
            name: (row["histories"], row["outcome"])
            for name, row in report["rows"].items()
        } == refused
        assert report["replacements"] == len(refused) == 10
        assert report["histories"] == {"loaded": 4, "missing-import": 28}
        assert report["call_histories"] == 4
        assert {
            name for name, row in report["rows"].items() if row["calls"] == "passed"
        } == {"c-inline/02", "libstdcxx/02"}
