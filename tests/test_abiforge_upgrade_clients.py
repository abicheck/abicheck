# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

from collections import Counter
from typing import Any

import pytest

from abiforge.model.l2_checklist import targets
from abiforge.model.upgrade_clients import EXPECTED, coverage
from abiforge.run import upgrade_c, upgrade_cpp


def _rows() -> dict[str, dict[str, Any]]:
    return {
        case: {
            "evidence": {
                "classification": "non-observable",
                "consumer": [{"outcome": "no-break"}],
                "layout_only": False,
                "targeted_client": {"outcome": expected},
            }
        }
        for case, expected in EXPECTED.items()
    }


def test_fixed_client_scope() -> None:
    assert EXPECTED.keys() <= {f"{t.seed}/{t.edit}" for t in targets().values()}
    assert len(EXPECTED) == 24
    assert {
        case.split("/")[1] for case in EXPECTED
    } == upgrade_c.EDITS | upgrade_cpp.EDITS
    assert Counter(EXPECTED.values()) == {
        "binary-break": 9,
        "source-break": 10,
        "layout-only": 5,
    }
    rows = _rows()
    assert coverage(rows) == {
        "generic": {"no-break": 24},
        "combined": dict(Counter(EXPECTED.values())),
        "targeted": dict(Counter(EXPECTED.values())),
    }
    # Keep the strongest independent observation once even with multiple clients.
    rows["c_elf/record_became_packed"]["evidence"]["consumer"].extend(
        [{"outcome": "binary-break"}] * 2
    )
    rows["c_core/typedef_retarget"] = {"error": "build failed"}
    rows["elf/alias"] = {"evidence": {"elf": {}}}
    assert coverage(rows)["combined"] == {
        "binary-break": 10,
        "source-break": 9,
        "layout-only": 4,
        "elf-fact": 1,
        "failed": 1,
    }


def test_frozen_scope_rejects_drift() -> None:
    rows = _rows()
    case = "c_elf/record_became_packed"
    rows[case]["evidence"]["targeted_client"]["outcome"] = "binary-break"
    with pytest.raises(ValueError, match="incorrect"):
        coverage(rows)
    del rows[case]
    with pytest.raises(ValueError, match="missing"):
        coverage(rows)
    rows = _rows()
    rows["c_core/other"] = rows[case]
    with pytest.raises(ValueError, match="additional"):
        coverage(rows)
