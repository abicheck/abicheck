# SPDX-License-Identifier: Apache-2.0
"""Exercise evidence boundaries and negative controls for the Packet replay."""

from __future__ import annotations

import platform
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from abiforge.checkers.protocol import Judgement
from abiforge.model.finding import Finding
from abiforge.model.upgrade_minimum import profiles
from abiforge.run import upgrade_flags as flags


def _result(verdict: str, *findings: Finding) -> Judgement:
    return Judgement(
        verdict, frozenset(f.kind for f in findings), frozenset(), findings
    )


def test_matrix_separates_misses_controls_and_uncertainty() -> None:
    old, short, smaller = profiles()[:3]
    pack4 = next(p for p in profiles() if p.id == "O2-p4-e0-w0")
    clean = _result("NO_CHANGE")
    assert flags._validate("L2", old, old, clean) == "TN"
    assert flags._validate("L2", old, short, clean) == "FN"
    risk = _result("COMPATIBLE_WITH_RISK")
    assert flags._validate("L3", old, pack4, risk) == "risk"
    assert flags._validate("L2", old, short, risk) == "risk"
    for level in ("L0", "L2", "L2+flags", "L3"):
        with pytest.raises(ValueError, match="FP"):
            flags._validate(level, old, pack4, _result("BREAKING"))
        with pytest.raises(ValueError, match="unknown"):
            flags._validate(level, old, short, _result("REFUSED"))
        with pytest.raises(ValueError, match="missing"):
            flags._validate(level, old, smaller, clean)


def test_exact_public_evidence_depends_on_available_context() -> None:
    old, short, smaller = profiles()[:3]
    size = Finding(
        "SYMBOL_SIZE_CHANGED",
        "packet",
        impact="BREAKING",
        old_value="24",
        new_value="20",
    )
    offset = Finding(
        "TYPE_FIELD_OFFSET_CHANGED",
        "Packet",
        impact="BREAKING",
        field_name="tail",
        old_value="96",
        new_value="80",
    )
    for level in ("L0", "L2"):
        assert flags._validate(level, old, smaller, _result("BREAKING", size)) == "TP"
        with pytest.raises(ValueError, match="SYMBOL_SIZE_CHANGED"):
            flags._validate(
                level,
                old,
                smaller,
                _result("BREAKING", replace(size, symbol="private")),
            )
    for level in ("L2+flags", "L3"):
        assert flags._validate(level, old, short, _result("BREAKING", offset)) == "TP"
        for damage in (
            size,
            replace(offset, impact="COMPATIBLE_WITH_RISK"),
            replace(offset, field_name="mode"),
            replace(offset, new_value="10"),
        ):
            with pytest.raises(ValueError, match="TYPE_FIELD_OFFSET_CHANGED"):
                flags._validate(level, old, short, _result("BREAKING", damage))


def test_transfer_checks_finding_values_even_when_verdict_agrees() -> None:
    rows = {
        p.id: {
            "layout": p.layout,
            "frozen": (42, 85, 119),
            "levels": {
                level: {"verdict": "BREAKING", "findings": [1]}
                for level in flags._LEVELS
            },
        }
        for p in profiles()
    }
    assert flags._transfer(rows, reduced=False) == {}
    changed = rows["O0-p4-e0-w1"]["levels"]
    assert isinstance(changed, dict)
    changed["L3"]["findings"] = [1, 2]
    assert "O0-p4-e0-w1" in flags._transfer(rows, reduced=False)["L3"]
    changed["L2"]["findings"] = [2]
    with pytest.raises(ValueError, match="L2 transfer failed"):
        flags._transfer(rows, reduced=False)


@pytest.mark.integration
@pytest.mark.skipif(
    (platform.system(), platform.machine()) != ("Linux", "x86_64")
    or not all(shutil.which(tool) for tool in ("g++", "nm", "readelf", "castxml")),
    reason="Linux x86-64 with G++, GNU binutils and CastXML",
)
def test_equal_size_break_and_data_control_have_identical_l2_inputs(
    tmp_path: Path,
) -> None:
    old, short = profiles()[:2]
    original, new = tmp_path / "old", tmp_path / "new"
    flags._build(original, "g++", old)
    client = flags._freeze(original, "g++", old)
    flags._build(new, "g++", short)
    assert flags._call(original, client) == (42, 85, 119)
    assert flags._call(new, client) == (42, 85, 0)
    baseline = {
        level: flags._snapshot(original, "g++", old, "castxml", level, "old")
        for level in flags._LEVELS
    }
    results = flags._scan(new, "g++", "castxml", baseline, old, short)
    twin = flags._twin(new, "g++", "castxml", client, baseline, old, short, results)
    assert twin["elf_sha256"] == flags._sha256(new / "libupgrade_flags.so")
    assert twin["header_sha256"] == flags._sha256(new / "api.hpp")
    assert twin["matched"] == twin["frozen"] == (42, 85, 0)
    assert twin["matched_on_break"] == (42, 85, 119)
    for level in ("L2+flags", "L3"):
        assert results[level]["outcome"] == "TP"
        assert twin["levels"][level]["outcome"] == "TN"
