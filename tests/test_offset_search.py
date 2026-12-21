# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import json
import platform
import shutil
from pathlib import Path

import pytest

from formal.experiments import counterexamples as search, layout_fragment as layout


def test_minimum_missing_and_wrong_member(tmp_path: Path, monkeypatch):
    export = layout.load_export()
    rows = export["rows"]
    picks = [
        next(r for r in rows if len(r["base"]) == n and r["pos"] == 0)
        for n in (4, 3, 1)
    ]
    rows = [dict(r, id=i) for i, r in enumerate(picks)]
    monkeypatch.setattr(layout, "load_export", lambda: {**export, "rows": rows})
    saved = tmp_path / "raw"
    saved.mkdir()
    for name, value in [
        ("profile", {"cc": "gcc", "target": "x86_64-linux-gnu"}),
        ("layout", {s: {str(r["id"]): r[s] for r in rows} for s in ("old", "new")}),
        (
            "clients",
            {"old": [[i, 1] for i in range(3)], "new": [[i, 0] for i in range(3)]},
        ),
        (
            "compare_gcc",
            {"changes": [{"kind": search.RULE, "symbol": "s1", "field_name": "bogus"}]},
        ),
    ]:
        (saved / f"{name}.json").write_text(json.dumps(value))
    out = tmp_path / "regressions"
    assert search.search(saved, out, "gcc") == {"missing-offset": 2, "wrong-member": 1}
    assert json.loads((out / "case_0" / "witness.json").read_bytes())["row"]["id"] == 2
    assert (out / "case_0" / "test_e10_2.py").exists()
    assert "struct s0" in (out / "case_0" / "new.h").read_text()


def test_incomplete_evidence_and_quiet_client():
    export = layout.load_export()
    row = next(
        r
        for r in export["rows"]
        if r["pos"] == 1 and len(r["base"]) == 2 and r["base"] == [1, 1]
    )
    i = row["id"]
    reads = {"old": [i, 1], "new": [i, 1]}
    probes = {s: {str(i): row[s]} for s in reads}

    def diagnosis(changes, measurements=probes):
        return search.diagnose(
            row,
            export["classes"][row["class"]],
            measurements,
            reads,
            changes,
            "x86_64-linux-gnu",
        )

    assert diagnosis([]) == "missing-offset"
    assert diagnosis([], {}) == "layout-evidence"
    assert diagnosis([{"kind": search.RULE}]) == "missing-identity"
    assert (
        diagnosis([{"kind": search.RULE, "field_name": "f1"}] * 2) == "duplicate-offset"
    )
    reads["new"] = [i, 0]
    assert diagnosis([]) == "provider-client"


@pytest.mark.integration
@pytest.mark.skipif(
    platform.machine() != "x86_64"
    or platform.system() != "Linux"
    or not all(shutil.which(c) for c in ("gcc", "castxml", "abicheck")),
    reason="requires native Linux tools",
)
def test_reproduce_single(tmp_path: Path):
    assert search.reproduce(0, tmp_path, "gcc") is None
