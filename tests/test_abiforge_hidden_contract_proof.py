# SPDX-License-Identifier: Apache-2.0
"""The Lean bridge rejects missing witnesses and overconfident schedules."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest

from abiforge.run.c_hidden_clients import PARAMETERS
from abiforge.run.hidden_contract_proof import verify_observations


def _observations() -> list[dict[str, Any]]:
    """Construct a full independent input without compiling native clients."""
    rows = []
    for family, param in PARAMETERS.items():
        public = {
            symbol: {
                "exports": [symbol],
                "declarations": [f"int {symbol}(unsigned key, {param});"],
            }
            for symbol in ("entry", "replacement")
        }
        for variant, results in [
            ("control", (17, 17)),
            ("hidden", (17, 29)),
            ("hidden0", (29, 17)),
            ("hidden_both", (29, 29)),
            ("visible", (127, 127)),
        ]:
            for selector, after in enumerate(results):
                rename = after == 127
                rows.append(
                    {
                        "family": family,
                        "selector": selector,
                        "variant": variant,
                        "before": 17,
                        "after": after,
                        "outcome": "missing_symbol" if rename else "returned",
                        "old_public": public["entry"],
                        "new_public": public["replacement" if rename else "entry"],
                        "client_sha256": hashlib.sha256(family.encode()).hexdigest(),
                        "verdict": "BREAKING" if rename else "NO_CHANGE",
                        "exit_code": 4 if rename else 0,
                    }
                )
    return rows


def test_partial_evidence_does_not_certify_success() -> None:
    proof = verify_observations(_observations()[::-1])
    assert set(proof) == set(PARAMETERS)
    assert len(proof) == 10
    for family in proof.values():
        assert family["minimum_selectors"] == [0, 1]
        results = {tuple(s["selectors"]): s["assessments"] for s in family["schedules"]}
        assert results[()]["visible"] == "incompatible"
        assert results[()]["hidden_both"] == "unknown"
        assert results[0,]["hidden"] == results[1,]["hidden0"] == "unknown"
        assert results[0,]["hidden0"] == results[1,]["hidden"] == "incompatible"
        assert results[0, 1]["control"] == "compatible"
        assert set(results[0, 1].values()) == {"compatible", "incompatible"}


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "duplicated",
        "client",
        "return",
        "loader",
        "declaration",
        "gate",
        "selector",
    ],
)
def test_incomplete_or_contradictory_evidence_is_rejected(fault: str) -> None:
    rows = _observations()
    if fault == "missing":
        rows.pop()
    elif fault == "duplicated":
        rows.append(rows[0])
    elif fault == "client":
        rows[-1]["client_sha256"] = "d" * 64
    elif fault == "return":
        rows[0]["after"] = 29
    elif fault == "loader":
        rows[-1]["outcome"] = "returned"
    elif fault == "declaration":
        rows[0]["old_public"] = rows[0]["new_public"] = {}
    elif fault == "gate":
        rows[0]["exit_code"] = 4
    elif fault == "selector":
        rows[0]["selector"] = False
    with pytest.raises(ValueError):
        verify_observations(rows)


def test_schedule_drift_fails_even_with_unchanged_client_results(
    tmp_path: Path,
) -> None:
    source = (
        Path(__file__).resolve().parents[1] / "formal/fixtures/hidden_schedules.csv"
    )
    broken = tmp_path / "schedules.csv"
    broken.write_text(
        source.read_text().replace("control,0,unknown", "control,0,compatible")
    )
    with pytest.raises(ValueError, match="partial assessment disagrees"):
        verify_observations(_observations(), schedule_table=broken)
