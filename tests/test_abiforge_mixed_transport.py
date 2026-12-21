# SPDX-License-Identifier: Apache-2.0
"""The mixed-transport certificate cannot hide a boundary or checker change."""

from __future__ import annotations

import struct
from dataclasses import asdict
from pathlib import Path

import pytest

from abiforge.model.mixed_transport import EXPORT, schedule
from abiforge.run.l2_mechanisms import verify_transfer
from abiforge.run.mixed_transport import verify_capture


def test_minimal_transport_classes() -> None:
    rows = schedule()
    assert len(rows) == 63
    reps = {(r.gp, r.fp): r.routes for r in rows if r.selected}
    assert set(reps) == {(0, 0), (0, 7), (5, 0), (5, 7), (6, 0), (0, 8), (6, 8)}
    assert len(set(reps.values())) == 7
    assert all(reps[r.rep_gp, r.rep_fp] == r.routes for r in rows)


@pytest.mark.parametrize("damage", ["missing", "duplicate", "boundary", "nonminimal"])
def test_invalid_pressure_schedule(tmp_path: Path, damage: str) -> None:
    lines = EXPORT.read_text(encoding="utf-8").splitlines()
    if damage == "missing":
        lines.pop()
    elif damage == "duplicate":
        lines[2] = lines[1]
    elif damage == "boundary":
        lines[-1] = "6,8,6,8,1,0,0,0,0,0"
    else:
        lines[2] = "0,1,0,1,1,1,1,0,1,1"
    path = tmp_path / "corrupt.csv"
    path.write_text("\n".join(lines), encoding="utf-8")
    with pytest.raises(ValueError):
        schedule(path)


def test_roll_back_gp_when_sse_exhausted() -> None:
    p = next(r for r in schedule() if (r.gp, r.fp) == (5, 8))
    # The last available GP register still carries the trailing long.
    words = [0] * 18
    words[5] = 37
    words[14] = 13
    words[15] = int.from_bytes(struct.pack("<d", 23.0), "little")
    words[16] = int.from_bytes(struct.pack("<d", 41.0), "little")
    verify_capture(p, False, words)
    words[5] = 0
    words[17] = 37
    with pytest.raises(ValueError, match="placement"):
        verify_capture(p, False, words)


@pytest.mark.parametrize("side", [0, 1])
def test_diagnostic_drift_on_break_or_control(side: int) -> None:
    rows = [{**asdict(p), "observations": [{"symbol": "Item"}, {}]} for p in schedule()]
    verify_transfer(rows)
    rows[1]["observations"][side]["symbol"] = "Other"
    with pytest.raises(ValueError, match="differs from representative"):
        verify_transfer(rows)


def test_backend_is_data_before_compilation(tmp_path: Path) -> None:
    """The CI runner accepts only known frontends, even with a hostile value."""
    import subprocess
    import sys

    marker = tmp_path / "executed"
    report = tmp_path / "report.json"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "abiforge.run.l2_mechanisms",
            str(report),
            "--backend",
            f"clang; touch {marker}",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 2 and "invalid choice" in proc.stderr
    assert not marker.exists() and not report.exists()
