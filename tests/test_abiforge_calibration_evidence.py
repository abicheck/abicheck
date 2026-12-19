# SPDX-License-Identifier: Apache-2.0
"""Directional release evidence and fail-closed acquisition controls."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest

from abiforge.model.calibration_evidence import PROFILES, EvidenceProfile, ScanStatus
from abiforge.model.config import BINARY, DWARF, HEADERS, HEADERS_STRIPPED, EvidenceSet
from abiforge.run import linux_calibration


@pytest.mark.parametrize(
    ("name", "old", "new", "common"),
    [
        ("L2", HEADERS_STRIPPED, HEADERS_STRIPPED, HEADERS_STRIPPED),
        ("L2-L0", HEADERS_STRIPPED, BINARY, BINARY),
        ("L0-L2", BINARY, HEADERS_STRIPPED, BINARY),
        ("L0", BINARY, BINARY, BINARY),
    ],
)
def test_both_sides_must_support_a_claim(
    name: str, old: EvidenceSet, new: EvidenceSet, common: EvidenceSet
) -> None:
    profile = PROFILES[name]
    assert (profile.old, profile.new, profile.effective) == (old, new, common)
    assert profile.receipt() == {
        "old": {
            "requested": sorted(old.atoms),
            "headers": "complete" if old == HEADERS_STRIPPED else "absent",
        },
        "new": {
            "requested": sorted(new.atoms),
            "headers": "complete" if new == HEADERS_STRIPPED else "absent",
        },
        "effective": sorted(common.atoms),
    }


@pytest.mark.parametrize("status", ["partial", "failed"])
@pytest.mark.parametrize("other", [BINARY, HEADERS_STRIPPED])
def test_incomplete_scan_is_never_binary_only(
    status: ScanStatus, other: EvidenceSet
) -> None:
    for profile, side in (
        (EvidenceProfile(HEADERS_STRIPPED, other, old_status=status), "old"),
        (EvidenceProfile(other, HEADERS_STRIPPED, new_status=status), "new"),
    ):
        assert profile.effective is None
        assert profile.receipt()["effective"] is None
        assert profile.receipt()[side] == {"requested": ["B", "H"], "headers": status}


def test_no_silent_upgrade_to_debug_evidence() -> None:
    for debug in (DWARF, HEADERS):
        with pytest.raises(ValueError, match="release pilots"):
            replace(PROFILES["L2"], old=debug)
        with pytest.raises(ValueError, match="release pilots"):
            replace(PROFILES["L2"], new=debug)


def test_omitted_headers_cannot_have_a_parse_failure() -> None:
    with pytest.raises(ValueError, match="without requesting headers"):
        replace(PROFILES["L0-L2"], old_status="failed")
    with pytest.raises(ValueError, match="without requesting headers"):
        replace(PROFILES["L2-L0"], new_status="partial")


@pytest.mark.parametrize(
    ("level", "header_sides"), [("L2-L0", [True, False]), ("L0-L2", [False, True])]
)
def test_real_runner_routes_inputs_per_side(
    level: str,
    header_sides: list[bool],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    scans = []

    def snapshot(so: Path, headers: list[Path], **kwargs: object) -> str:
        scans.append(
            (so.parent.name, bool(headers), kwargs["is_cxx"], kwargs["compiler"])
        )
        return so.parent.name

    monkeypatch.setattr(linux_calibration, "snapshot", snapshot)
    monkeypatch.setattr(linux_calibration, "verify_release_evidence", lambda *_: None)
    judge = Mock()
    monkeypatch.setattr(linux_calibration, "CHECKER", judge)
    linux_calibration._scan(
        tmp_path / "old", tmp_path / "new", "clang", PROFILES[level], True
    )
    assert scans == [
        ("old", header_sides[0], True, "g++"),
        ("new", header_sides[1], True, "g++"),
    ]
    judge.judge.assert_called_once_with("old", "new")


@pytest.mark.parametrize("status", ["partial", "failed"])
def test_invalid_header_never_reaches_checker(
    tmp_path: Path, status: ScanStatus
) -> None:
    profile = replace(PROFILES["L2"], new_status=status)
    with pytest.raises(ValueError, match="incomplete scan"):
        linux_calibration._scan(
            tmp_path / "1", tmp_path / "2", "castxml", profile, False
        )
