# SPDX-License-Identifier: Apache-2.0
"""Independent offset verification, bounded Lean conformance and native replay."""

from __future__ import annotations

import json
import platform
import shutil
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from abicheck.policy.offset_certificate import (
    LayoutEvidence,
    OffsetClaim,
    verify_offsets,
)
from abiforge.run import offset_pilot as pilot

OLD = LayoutEvidence("rec", "x86_64-linux-gnu", True, (("a", 0), ("b", 32)))
NEW = replace(OLD, fields=(("a", 0), ("b", 64), ("x", 32)))
ROW = OffsetClaim("rec", "b", "32", "64", "BREAKING")
TABLE = json.loads(
    (pilot.FORMAL / "lean/fires_truth_table.json").read_text(encoding="utf-8")
)["rows"]


@pytest.mark.parametrize(("old", "new", "fires"), TABLE)
def test_lean_projection(old: int | None, new: int | None, fires: bool) -> None:
    before = replace(OLD, fields=(("b", old),))
    after = replace(NEW, fields=(("b", new),))
    claim = replace(ROW, old_bits=str(old), new_bits=str(new))
    result = verify_offsets(before, after, before, after, (claim,) if fires else ())
    if None in (old, new):
        assert result.status == "unknown"
    else:
        assert result.status == ("verified" if fires else "no_offset_change")
    assert verify_offsets(
        before, after, before, after, () if fires else (claim,)
    ).status in {"unknown", "rejected"}


@pytest.mark.parametrize(
    "claims",
    [
        (),
        (ROW, ROW),
        (replace(ROW, record="other"),),
        (replace(ROW, field="a"),),
        (replace(ROW, old_bits="64", new_bits="32"),),
        (replace(ROW, unit="bytes"),),
        (replace(ROW, decision="COMPATIBLE"),),
        (replace(ROW, version=2),),
        (replace(ROW, rule="type_size_changed"),),
        (replace(ROW, new_bits="8"),),
    ],
)
def test_invalid_projection(claims: tuple[OffsetClaim, ...]) -> None:
    assert verify_offsets(OLD, NEW, OLD, NEW, claims).status == "rejected"


@pytest.mark.parametrize(
    "fields",
    [
        (("a", 0), ("b", 0)),
        (("b", 32), ("b", 64)),
        (("b", -8),),
        (("b", 7),),
        (("", 32),),
        (("b", False),),
    ],
)
def test_invalid_layout(fields: tuple[tuple[str, int], ...]) -> None:
    bad = replace(OLD, fields=fields)
    assert verify_offsets(bad, NEW, bad, NEW, (ROW,)).status == "rejected"


def test_exposure_and_evidence() -> None:
    assert verify_offsets(OLD, NEW, NEW, OLD, (ROW,)).status == "rejected"
    for layout in (
        replace(OLD, exposed=None),
        replace(OLD, target="other"),
        replace(OLD, fields=()),
        replace(OLD, exposed=False),
        replace(OLD, record="other"),
    ):
        assert verify_offsets(layout, NEW, layout, NEW, (ROW,)).status == "unknown"
    old, new = replace(OLD, exposed=False), replace(NEW, exposed=False)
    assert verify_offsets(old, new, old, new, ()).status == "opaque"
    assert verify_offsets(old, new, old, new, (ROW,)).status == "rejected"


def test_complete_insertions_and_preservation() -> None:
    assert {pilot.fields(c) for c in pilot.CASES} == {
        ("x", "a", "b"),
        ("a", "x", "b"),
        ("a", "b", "x"),
    }
    assert len(pilot.CASES) == 3


@pytest.mark.integration
@pytest.mark.skipif(
    sys.platform != "linux" or platform.machine() != "x86_64",
    reason="Linux SysV x86-64",
)
def test_native_recheck(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    if not all(shutil.which(t) for t in ("gcc", "castxml", "bash", "abicheck")):
        pytest.skip("native pilot needs gcc, castxml, bash and abicheck")
    root = tmp_path / "evidence"
    monkeypatch.setenv("CC", "gcc")
    monkeypatch.setattr(sys, "argv", ["pilot", str(root)])
    pilot.main()
    path = root / "receipt.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert [len(case["public"]["claims"]) for case in saved["cases"]] == [2, 1, 0]
    monkeypatch.setattr(sys, "argv", ["pilot", str(root), "--replay"])
    monkeypatch.setenv("PATH", "")
    pilot.main()
    saved["cases"][1]["public"]["claims"][0]["old_bits"] = "0"
    path.write_text(
        json.dumps(saved, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="receipt or evidence"):
        pilot.main()
    report = root / "middle" / "exposed.json"
    data = json.loads(report.read_text(encoding="utf-8"))
    for row in data["changes"]:
        if row["kind"] == "type_field_offset_changed":
            row["new_value"] = "8"
    report.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="incorrect directed offsets"):
        pilot.main()
