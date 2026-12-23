# SPDX-License-Identifier: Apache-2.0
"""Validate stripped pointer packing risks against an independent old client."""

from __future__ import annotations

import platform
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from abiforge.checkers.protocol import Judgement
from abiforge.model.finding import Finding
from abiforge.run import l2_mechanisms as runner
from abiforge.run.c_contract_evidence import packing

_RISK = Finding(
    "LAYOUT_BUILD_CONFIG_UNVERIFIED",
    "Row",
    field_name="value",
    affected_symbols=("read_value",),
)


def _answer(*findings: Finding, verdict: str = "COMPATIBLE_WITH_RISK") -> Judgement:
    return Judgement(
        verdict, frozenset(f.kind for f in findings), frozenset(), findings
    )


@pytest.mark.parametrize("pack", [1, 2])
@pytest.mark.parametrize(
    "bad",
    [
        _answer(verdict="NO_CHANGE"),
        _answer(_RISK, verdict="BREAKING"),
        _answer(replace(_RISK, kind="TYPE_FIELD_OFFSET_CHANGED")),
        _answer(replace(_RISK, symbol="Other")),
        _answer(replace(_RISK, field_name="tag")),
        _answer(replace(_RISK, affected_symbols=("get_row",))),
        _answer(_RISK, replace(_RISK, symbol="Other")),
    ],
)
def test_risk_requires_exact_hazard_and_no_spurious_finding(
    pack: int, bad: Judgement
) -> None:
    assert runner._pack_status("pointer", pack, _answer(_RISK)) == "risk"
    with pytest.raises(ValueError, match="pointer"):
        runner._pack_status("pointer", pack, bad)


@pytest.mark.parametrize(
    ("surface", "pack"),
    [("opaque", 1), ("opaque", 2), ("pointer", 4), ("pointer", None), ("object", 4)],
)
def test_controls_reject_all_warnings(surface: str, pack: int | None) -> None:
    assert runner._pack_status(surface, pack, _answer(verdict="NO_CHANGE")) == "control"
    with pytest.raises(ValueError, match="unexpected packing alarm"):
        runner._pack_status(surface, pack, _answer(_RISK))
    with pytest.raises(ValueError, match="unexpected packing alarm"):
        runner._pack_status(surface, pack, _answer(_RISK, verdict="NO_CHANGE"))


@pytest.mark.integration
@pytest.mark.skipif(
    platform.system() != "Linux" or platform.machine() != "x86_64",
    reason="SysV AMD64 LP64",
)
@pytest.mark.parametrize("pack", [1, 2, 4, None])
def test_frozen_client_sees_old_byte_move_only_on_public_pack(
    tmp_path: Path, pack: int | None
) -> None:
    if not all(shutil.which(tool) for tool in ("gcc", "readelf", "castxml")):
        pytest.skip("needs GCC, readelf and CastXML")
    row = (
        runner._pack(tmp_path, "castxml", "pointer", None)
        if pack is None
        else packing(tmp_path, "castxml", pack)
    )
    changed = pack in (1, 2)
    assert row["status"] == ("risk" if changed else "control")
    assert row["old_client"] == {
        "old": {"getter": 42, "value_byte": 42},
        "new": {"getter": 42, "value_byte": 0 if changed else 42},
    }
    if pack is not None:
        assert row["with_options"]["verdict"] == (
            "BREAKING" if changed else "NO_CHANGE"
        )
    if pack is None:
        assert row["builds"]["old"]["elf_sha256"] != row["builds"]["new"]["elf_sha256"]
