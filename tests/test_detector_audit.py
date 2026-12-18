# SPDX-License-Identifier: Apache-2.0
"""Audit truth, raw finding values, policy impact and the lost interaction."""

from __future__ import annotations

import platform
import shutil
from dataclasses import replace
from pathlib import Path

import pytest

from abicheck.model import AbiSnapshot, RecordType, TypeField
from abiforge.checkers.array_address import address_assertion
from abiforge.checkers.detector_audit import AddressFacts, acquired, compare
from abiforge.run.detector_audit import (
    _acquisition,
    _policy,
    baseline_passed,
    campaign,
    challenge,
)
from tests.regressions import manifest


def _snapshot(tag: int | None, sibling: int) -> AbiSnapshot:
    return AbiSnapshot(
        library="librows.so",
        version="1",
        types=[
            RecordType(
                name="Row",
                kind="struct",
                size_bits=16,
                fields=[
                    TypeField(name="tag", type="unsigned char", offset_bits=tag),
                    TypeField(
                        name="sibling", type="unsigned char", offset_bits=sibling
                    ),
                ],
            )
        ],
    )


@pytest.mark.parametrize(
    ("offset", "status"), [(0, "pass"), (16, "fail"), (None, "inconclusive")]
)
def test_missing_and_incorrect_acquisition_are_distinct(offset, status):
    facts = acquired(_snapshot(offset, 8))
    assert facts == AddressFacts(16, offset, 8)
    assert _acquisition((False, False, 2), facts).status == status


def test_correct_verdict_does_not_excuse_dropped_member_or_policy_downgrade():
    old, new = (False, False, 2), (False, True, 2)
    before, after = _snapshot(0, 8), _snapshot(8, 0)
    raw, result = compare(before, after)
    assert result.verdict == "BREAKING"
    assertion = address_assertion(old, new)
    assert assertion.judge(raw).status == "pass"
    assert _policy(assertion, result, False).status == "pass"
    assert (
        _policy(assertion, replace(result, findings=result.findings[:1]), False).status
        == "fail"
    )
    assert challenge(old, new, acquired(after), raw, result) == {
        "missing-offset",
        "drop-member",
        "swap-direction",
        "policy-downgrade",
    }
    assert _policy(assertion, result, False).status == "pass"


@pytest.mark.integration
def test_detector_audit_matrix(tmp_path: Path) -> None:
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        pytest.skip("requires Linux x86-64")
    for name in ("gcc", "castxml", "readelf"):
        if not shutil.which(name):
            pytest.skip(f"requires {name}")

    report = campaign(tmp_path)
    assert report["baseline"] == {
        "planned": 144,
        "passed": 144,
        "selected": 2,
        "unknown": 0,
        "failed": 0,
    }
    assert report["checker_transfer"] == "unproved"
    assert report["lost_faults"] == ["multi-edit-mask"]
    assert all(
        c["matched"] and c["corruption_rejected"] for c in report["controls"].values()
    )
    matrix = report["fault_matrix"]
    assert not set(matrix).intersection(report["historical"])
    assert set(report["historical"]) <= set(manifest.all_ids())
    assert list(report["historical"].values()) == ["not replayed"]
    assert len(report["acquisition"]) == 12
    assert sum(t["selected"] for t in report["trials"]) == 2
    assert {
        k: (len(v["detected_by"]), len(v["selected_hits"])) for k, v in matrix.items()
    } == {
        "drop-member": (72, 1),
        "missing-offset": (144, 2),
        "swap-direction": (120, 2),
        "omit-size": (96, 1),
        "multi-edit-mask": (36, 0),
        "policy-downgrade": (120, 2),
    }
    for index, trial in enumerate(report["trials"]):
        old, new = trial["old"], trial["new"]
        detected = index in matrix["multi-edit-mask"]["detected_by"]
        assert detected == (old[0] != new[0] and old[1] != new[1])
    assert baseline_passed(report)
    assert not baseline_passed({**report, "trials": report["trials"][:-1]})
    assert not baseline_passed({**report, "controls": {}})
