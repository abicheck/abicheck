# SPDX-License-Identifier: Apache-2.0
"""Verify the directed Clang schedule against Lean and fresh stripped builds."""

from __future__ import annotations

import csv
import json
import os
import platform
from collections import Counter
from itertools import product
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.clang_routes import (
    CELLS,
    ROUTES,
    mode,
    refusal,
    representative,
    schedule,
)
from abiforge.run.clang_routes import audit
from abiforge.run.clang_routes_verify import _outcome, summarize, validate_route, verify

ROUTE = {r.name: r for r in ROUTES}


def test_projection_and_endpoint_minimum() -> None:
    with (Path(__file__).parents[1] / "formal/fixtures/clang_routes.csv").open() as f:
        table = list(csv.DictReader(f))
    assert len(table) == 48
    assert Counter(mode(r) for r in ROUTES) == {"plain": 17, "group": 1, "distinct": 2}
    assert len(ROUTE) == len(ROUTES)
    for r in ROUTES:
        rows = [row for row in table if row["mode"] == mode(r)]
        basis = set(schedule(r, False))
        for cell, row in zip(CELLS, rows, strict=True):
            assert (int(row["old"]), int(row["new"])) == cell
            assert row["refused"] == str(refusal(r, cell)).lower()
            k = representative(r, cell)
            assert k == (int(row["representative_old"]), int(row["representative_new"]))
            assert k in basis

        # Enumerate all 256 possible build subsets independently of Lean.
        def covers(old: int, new: int) -> bool:
            return {
                representative(r, (i, j))
                for i, j in CELLS
                if old & (1 << i) and new & (1 << j)
            } == basis

        minimum = min(
            a.bit_count() + b.bit_count()
            for a, b in product(range(16), repeat=2)
            if covers(a, b)
        )
        assert minimum == sum(len({x[n] for x in basis}) for n in (0, 1))
        assert minimum == (4 if mode(r) == "plain" else 6)


def test_directed_layout_oracle() -> None:
    finding = [
        "TYPE_SIZE_CHANGED",
        "Packet",
        "BREAKING",
        None,
        "32",
        "64",
        None,
        [],
        None,
    ]
    changed = {
        "verdict": "BREAKING",
        "kinds": ["TYPE_SIZE_CHANGED"],
        "findings": [finding],
    }
    clean = {"verdict": "NO_CHANGE", "kinds": [], "findings": []}
    r = ROUTE["reentrant"]
    assert _outcome(r, 0, 1, changed, False) == "breaking"
    assert _outcome(r, 0, 1, clean, True) == "unobserved"
    with pytest.raises(ValueError, match="measured bits"):
        _outcome(r, 1, 0, changed, False)
    with pytest.raises(ValueError, match="control"):
        _outcome(r, 1, 1, changed, False)
    with pytest.raises(ValueError, match="profile refusal"):
        _outcome(r, 1, 3, clean, False)
    with pytest.raises(ValueError, match="expected TYPE_SIZE_CHANGED"):
        _outcome(r, 0, 1, clean, False)


def test_replay_does_not_collapse_a_hash_or_warning_difference() -> None:
    route = ROUTE["tune"]
    clean = {"verdict": "NO_CHANGE", "kinds": [], "findings": []}
    providers = {
        side + str(i): {
            "sha256": sha * 64,
            "choice": route.choices[i],
            "witness": route.values[i % 2],
        }
        for side, sha in (("old", "a"), ("new", "b"))
        for i in range(4)
    }
    rows = {f"{i}{j}": {"matched": clean, "default": clean} for i, j in CELLS}
    data = {"providers": providers, "rows": rows}
    assert validate_route(route, data, True)["matched"] == {"control": 16}
    providers["old2"]["sha256"] = "c" * 64
    with pytest.raises(ValueError, match="diverged"):
        validate_route(route, data, True)
    providers["old2"]["sha256"] = "a" * 64
    rows["32"]["default"] = {**clean, "verdict": "BREAKING"}
    with pytest.raises(ValueError, match="diverged"):
        validate_route(route, data, True)
    rows.pop("32")
    with pytest.raises(ValueError, match="incomplete"):
        validate_route(route, data, True)


@pytest.mark.integration
@pytest.mark.abiforge_full
@pytest.mark.timeout(1800)
def test_clang_directed_upgrades(tmp_path: Path) -> None:
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(t) for t in ("clang-19", "ld.lld-19", "nm", "readelf")
    ):
        pytest.skip("requires native Clang 19, LLD 19 and binutils on Linux AMD64")

    def run(full: bool):
        root = tmp_path / ("all builds" if full else "reduced builds")
        root.mkdir()
        report = audit(root, "clang-19", full=full)
        report["summary"] = summarize(report)
        return json.loads(json.dumps(report))

    compact = run(False)
    verify(compact)
    assert compact["summary"]["builds"] == 86
    assert compact["summary"]["comparisons"] == 92
    assert compact["summary"]["outcomes"]["matched"] == {
        "control": 50,
        "breaking": 24,
        "refused-control": 6,
        "refused-change": 6,
        "compatible-addition": 4,
        "allocator-risk": 2,
    }
    if os.environ.get("GITHUB_EVENT_NAME") in ("schedule", "workflow_dispatch"):
        reference = run(True)
        verify(compact, reference)
        assert reference["summary"]["builds"] == 160
        assert reference["summary"]["comparisons"] == 320
