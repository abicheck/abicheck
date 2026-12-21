# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from abiforge.model.upgrade_minimum import profiles
from abiforge.run.upgrade_summary import _flags, collect


def _matrix() -> dict[str, Any]:
    levels = ("L0", "L2", "L2+flags", "L3")
    return {
        "mode": "full",
        "counts": {level: {"TP": 56, "TN": 8} for level in levels},
        "transfer": dict.fromkeys(levels, True),
        "producers": {
            cc: {
                "rows": {
                    p.id: {
                        "layout": p.layout,
                        "representative": p.representative,
                        "frozen": [42, 85, 119]
                        if p.layout == profiles()[0].layout
                        else [42, 85, 0],
                        "levels": {
                            level: {
                                "outcome": "TN"
                                if p.layout == profiles()[0].layout
                                else "TP"
                            }
                            for level in levels
                        },
                    }
                    for p in profiles()
                }
            }
            for cc in ("g++", "clang++")
        },
    }


def test_aggregate_cannot_claim_transfer_across_different_findings() -> None:
    report = _matrix()
    assert _flags(report)["representatives_per_producer"] == 11
    row = report["producers"]["g++"]["rows"]["O0-p0-e0-w0"]
    row["levels"]["L3"]["findings"] = ["extra"]
    with pytest.raises(ValueError, match="summary"):
        _flags(report)
    report["transfer"]["L3"] = False
    assert _flags(report)["transfer"]["L3"] is False
    row["levels"]["L2"]["findings"] = ["extra"]
    with pytest.raises(ValueError, match="differs"):
        _flags(report)


def test_summary_requires_complete_campaign(tmp_path: Path) -> None:
    report = _matrix()
    report["mode"] = "reduced"
    with pytest.raises(ValueError, match="full"):
        _flags(report)
    report["mode"] = "full"
    report["counts"]["L2"]["TP"] -= 1
    with pytest.raises(ValueError, match="summary"):
        _flags(report)
    report["producers"]["clang++"]["rows"].popitem()
    with pytest.raises(ValueError, match="incomplete"):
        _flags(report)
    (tmp_path / "checklist.json").write_text(
        json.dumps({"backend": "clang", "diagnostics": {}})
    )
    with pytest.raises(ValueError, match="backend"):
        collect(tmp_path, "castxml")
    with pytest.raises(ValueError, match="incomplete"):
        collect(tmp_path, "clang")
