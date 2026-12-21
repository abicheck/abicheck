# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

from itertools import combinations_with_replacement, product

import pytest

from formal.experiments.explicit_contracts import compare


def contract(**clauses):
    return dict(schema=1, symbol="process", clauses=clauses)


def test_direction_over_all_small_closed_intervals():
    intervals = list(combinations_with_replacement(range(-2, 3), 2))
    for a, b in product(intervals, repeat=2):
        left, right = (
            {n for n in range(-2, 3) if low <= n <= high} for low, high in (a, b)
        )
        for field, allowed in (
            ("input_range", left <= right),
            ("result_range", right <= left),
        ):
            row = compare(contract(**{field: list(a)}), contract(**{field: list(b)}))
            assert (row["status"] == "preserved") == allowed
            if not allowed:
                witness = row["counterexamples"][field]["value"]
                assert witness in (
                    left - right if field == "input_range" else right - left
                )


@pytest.mark.parametrize(
    "key,before,after",
    [
        ("alignment", 4, 8),
        ("min_bytes", 1, 16),
        ("nonnull", False, True),
        ("returns_nonnull", True, False),
        ("ownership", "borrow", "consume"),
    ],
)
def test_stronger_preconditions_and_weaker_guarantees(key, before, after):
    a, b = contract(**{key: before}), contract(**{key: after})
    assert compare(a, b)["status"] == "incompatible"
    assert compare(b, a)["status"] == (
        "incompatible" if key == "ownership" else "preserved"
    )


@pytest.mark.parametrize(
    "clauses",
    [
        {},
        {"alignment": 3},
        {"min_bytes": True},
        {"input_range": [3, 0]},
        {"formula": "x>0"},
    ],
)
def test_partial_models_never_claim_success(clauses):
    assert compare(contract(**clauses), contract(**clauses))["status"] == "unknown"
    assert compare(contract(), contract(nonnull=True))["status"] == "unknown"
