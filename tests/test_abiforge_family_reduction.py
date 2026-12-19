# SPDX-License-Identifier: Apache-2.0
"""The prebuild plan is complete, reproducible and independent of native tools."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from abiforge.model.family_reduction import EXPORT, schedule


def test_plan_before_compilation(tmp_path: Path) -> None:
    output = tmp_path / "plan.json"
    # A Python-only process with no site packages, no toolchain and no
    # previous receipts must emit the same checked schedule as the runner.
    subprocess.run(
        [
            sys.executable,
            "-S",
            "-m",
            "abiforge.run.family_reduction",
            str(output),
            "--mode",
            "plan",
        ],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, "PATH": ""},
        check=True,
        timeout=30,
    )
    plan = json.loads(output.read_text(encoding="utf-8"))
    assert (plan["domain_size"], plan["representatives"]) == (66, 14)
    assert len(plan["rows"]) == 66
    for count in (2, 5):
        for family, widths in (
            ("nested", [1, 4, 8]),
            ("template", [1, 5, 9]),
            ("template_static", [1]),
        ):
            rows = [
                r for r in plan["rows"] if r["family"] == family and r["count"] == count
            ]
            assert [r["width"] for r in rows] == list(range(1, 12))
            assert [
                r["width"] for r in rows if r["width"] == r["representative"]
            ] == widths
            for r in rows:
                kept = rows[r["representative"] - 1]
                assert all(r[k] == kept[k] for k in ("stride", "offset", "size"))


@pytest.mark.parametrize(
    "damage", ["hole", "duplicate", "wrong_offset", "nonminimal", "cross_boundary"]
)
def test_bad_certificate_never_drives_builds(tmp_path: Path, damage: str) -> None:
    lines = EXPORT.read_text(encoding="utf-8").splitlines()
    if damage == "hole":
        del lines[-1]
    elif damage == "duplicate":
        lines[2] = lines[1]
    elif damage == "wrong_offset":
        lines[2] = "nested,2,2,1,8,15,20"
    elif damage == "nonminimal":
        lines[2] = "nested,2,2,2,8,16,20"
    else:
        lines[4] = "nested,2,4,1,12,24,28"
    fixture = tmp_path / "corrupt.csv"
    fixture.write_text("\n".join(lines), encoding="utf-8")
    with pytest.raises(ValueError):
        schedule(fixture)
