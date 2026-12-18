# SPDX-License-Identifier: Apache-2.0
"""Bounded transfer at the raw matched-field detector boundary."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from abicheck.model import AbiSnapshot, RecordType, TypeField
from abiforge.checkers.detector_audit import acquired, compare
from abiforge.checkers.detector_transfer import OffsetRow, offset_rows
from abiforge.run import detector_transfer
from abiforge.run.detector_audit import challenge


def test_full_offset_grid_and_mask_counterexample(capsys):
    assert detector_transfer.main() == 0
    report = json.loads(capsys.readouterr().out)
    assert report["offsets_bits"] == [
        0,
        8,
        64,
        128,
        256,
        384,
        768,
        65536,
        2097664,
        None,
    ]
    assert report["cases"] == 3 * 10**2 * 4
    assert report["keys"] == 300
    assert report["evidence"] == {
        "unknown": 3 * (10**2 - 9**2) * 4,
        "unchanged": 3 * 9 * 4,
        "moved": 3 * 9 * 8 * 4,
    }
    assert report["mismatches"] == []
    assert report["raw_conflicting_keys"] == 0
    mask = report["multi_edit_mask"]
    assert mask["conflicting_keys"] == 3 * 9 * 8
    assert mask["conflicts_after_adding_signedness_change"] == 0
    assert mask["counterexample"]["key"] == {
        "field": "tag",
        "namespace": None,
        "old_bits": 0,
        "new_bits": 8,
    }
    assert report["checker_transfer"] == "unproved"
    assert report["retain_full_matrix"] is True


def test_sixteen_bit_offset_key_would_lose_a_real_raw_row():
    assert offset_rows("tag", "api", 0, 0, False, False) == ()
    assert offset_rows("tag", "api", 0, 65536, False, False) == (
        OffsetRow("Row", "api::Row", "tag", "0", "65536", True),
    )


def _snapshot(signed: bool, offset: int) -> AbiSnapshot:
    return AbiSnapshot(
        library="librows.so",
        version="1",
        types=[
            RecordType(
                name="Row",
                kind="struct",
                size_bits=16,
                fields=[
                    TypeField(
                        name="tag",
                        type="signed char" if signed else "unsigned char",
                        offset_bits=offset,
                    ),
                    TypeField(
                        name="sibling", type="unsigned char", offset_bits=8 - offset
                    ),
                ],
            )
        ],
    )


def test_replay_counterexample_against_the_d1_challenge():
    witness = detector_transfer.audit()["multi_edit_mask"]["counterexample"]
    for signed, outcome in (
        (False, "unchanged_signedness_hits"),
        (True, "changed_signedness_hits"),
    ):
        old = _snapshot(False, witness["key"]["old_bits"])
        new = _snapshot(signed, witness["key"]["new_bits"])
        raw, policy = compare(old, new)
        hits = challenge(
            (False, False, 2), (signed, True, 2), acquired(new), raw, policy
        )
        assert witness[outcome] == ["multi-edit-mask" in hits]


@pytest.mark.parametrize(
    "fault", ["duplicate", "owner", "direction", "missing-evidence"]
)
def test_bad_projection_blocks_transfer(monkeypatch, fault):
    def corrupt(field, namespace, old_bits, new_bits, before, after):
        rows = offset_rows(field, namespace, old_bits, new_bits, before, after)
        if (field, namespace, before, after) != ("tag", "api", False, True):
            return rows
        if fault == "missing-evidence":
            if old_bits is None and new_bits == 8:
                return (OffsetRow("Row", "api::Row", field, "0", "8", True),)
            return rows
        if (old_bits, new_bits) != (0, 8):
            return rows
        if fault == "duplicate":
            return rows + rows
        if fault == "owner":
            return (replace(rows[0], owner_matches=False),)
        return (replace(rows[0], old_bits="8", new_bits="0"),)

    monkeypatch.setattr(detector_transfer, "offset_rows", corrupt)
    report = detector_transfer.audit()
    assert report["passed"] is False
    assert report["raw_conflicting_keys"] == 1
    assert len(report["mismatches"]) == 1
    assert report["mismatches"][0]["signed"] == [False, True]
