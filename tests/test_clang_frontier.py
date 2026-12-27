# SPDX-License-Identifier: Apache-2.0
"""Check the i386 projection, observable guardrails and remaining driver inventory."""

from __future__ import annotations

import csv
import json
import platform
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.clang_abi import HISTORIES
from abiforge.model.clang_frontier import (
    GRID,
    cell_id,
    expected,
    options,
    representative,
    schedule,
)
from abiforge.model.clang_routes import ROUTES
from abiforge.run.clang_abi_verify import argument_inventory, inventory
from abiforge.run.clang_frontier import audit
from abiforge.run.clang_frontier_verify import (
    candidate_dispositions,
    ledger,
    summarize,
    verify,
    verify_grid,
)


def test_i386_lean_projection() -> None:
    table = Path(__file__).resolve().parents[1] / "formal/fixtures/clang_i386.csv"
    with table.open() as fh:
        rows = list(csv.reader(fh))
    histories = ["".join(str(int(b)) for b in h) for h in HISTORIES]
    assert rows[1:] == [
        [histories[i], histories[j], str(k), cell_id(representative((i, j, k)))]
        for i, j, k in GRID
    ]
    assert len(schedule(True)) == 32
    assert len(schedule(False)) == len({tuple(expected(c)) for c in GRID}) == 8
    for c in GRID:
        assert expected(c) == expected(representative(c))


def test_reject_wrong_baseline_and_missing_rows() -> None:
    with pytest.raises(ValueError, match="domain"):
        verify_grid({}, False)
    old = {
        "flags": list(options((0, 0, 0))),
        "witness": expected((1, 0, 0)),
        "sha256": "0" * 64,
    }
    with pytest.raises(ValueError, match="baseline"):
        verify_grid({"old": old, **{cell_id(c): {} for c in schedule(False)}}, False)


@pytest.mark.integration
@pytest.mark.abiforge_full
@pytest.mark.timeout(600)
def test_remaining_clang_candidates(tmp_path: Path) -> None:
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(t) for t in ("clang-19", "ld.lld-19", "nm", "readelf")
    ):
        pytest.skip("requires Clang 19, LLD 19 and binutils on Linux AMD64")

    def run(full: bool):
        root = tmp_path / ("all" if full else "short")
        root.mkdir()
        report = audit(root, "clang-19", full=full)
        report["summary"] = summarize(report)
        return json.loads(json.dumps(report))

    compact = run(False)
    reference = run(True)
    verify(compact, reference)
    assert reference["summary"]["i386"] == {
        "comparisons": 32,
        "matched_breaks": 28,
        "controls": 4,
        "missed_without_overrides": 28,
    }
    # Cross-check candidate accounting against the two other schedules.
    # The CLI additionally revalidates their measured receipts.
    help_options = reference["help_options"]
    first = inventory(help_options)
    tokens = [t for route in ROUTES for choice in route.choices for t in choice.split()]
    second = argument_inventory(help_options, tokens)
    previous = {
        "candidates": first["candidate_spellings"],
        "pending": set(first["pending_candidates"]) & set(second["pending_candidates"]),
    }
    summary = ledger(reference, previous)
    assert summary == {
        "candidates": 91,
        "linked": 85,
        "unclassified": [],
        "driver_limits": [
            "-fasync-exceptions",
            "-fno-rtti-data",
            "-fxl-pragma-pack",
            "-mcpu=<value>",
            "-regcall4",
        ],
        "link_limits": ["-fsjlj-exceptions"],
    }
    fixture = (
        Path(__file__).resolve().parents[1]
        / "formal/fixtures/clang_driver_inventory.tsv"
    )
    with fixture.open() as stream:
        expected = dict(csv.reader(stream, delimiter="\t"))
    assert candidate_dispositions(help_options, summary) == expected

    reference["grid"]["220"]["sha256"] = "1" * 64
    with pytest.raises(ValueError, match="alias"):
        verify(reference)
    compact["grid"]["100"]["matched"]["findings"][0][1] = "add"
    with pytest.raises(ValueError, match="make"):
        verify(compact)
    compact["limits"].clear()
    with pytest.raises(ValueError, match="incomplete"):
        verify(compact)
