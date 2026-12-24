# SPDX-License-Identifier: Apache-2.0
"""A review group reads the same wherever the sources are checked out."""

from __future__ import annotations

import itertools
from dataclasses import replace

import pytest

from abicheck.checker_policy import ChangeKind, Verdict
from abicheck.model.change import Change
from abicheck.model.identity import entity_id_for_type
from abicheck.policy.severity import IssueCategory
from abicheck.report.finding import ReportFinding
from abicheck.report.review_groups import ReviewGroup, build_review_groups

_ROOTS = [f"/{a}/{b}" for a in ("home/u", "tmp/x y", "w", "srv/build") for b in "12345"]


def _groups(root: str, order: tuple[int, ...]) -> list[ReviewGroup]:
    changes = [
        Change(
            kind=ChangeKind.TYPE_FIELD_OFFSET_CHANGED,
            symbol="Record",
            description=f"Field offset changed: Record::{field}",
            old_value=str(32 * i),
            new_value=str(32 * i + 32),
            entity_id=entity_id_for_type((), "Record"),
            source_location=f"{root}/api/record.hpp:{i + 1}",
        )
        for i, field in enumerate("abc")
    ]
    found = build_review_groups(
        [
            ReportFinding(changes[i], Verdict.BREAKING, IssueCategory.ABI_BREAKING)
            for i in order
        ]
    )
    return [replace(g, member_finding_ids=()) for g in found]


@pytest.mark.parametrize("root", _ROOTS)
def test_neither_checkout_nor_input_order_shows(root: str) -> None:
    want = _groups("/reference", (0, 1, 2))
    assert len(want) == 1 and "Record::" in want[0].consequence
    for order in itertools.permutations(range(3)):
        assert _groups(root, order) == want
