# SPDX-License-Identifier: Apache-2.0
"""The coverage table states what the campaigns really declare."""

from __future__ import annotations

import csv
import re
from pathlib import Path

from abicheck.model.change_catalog.kinds import ChangeKind
from abiforge.model.claim_rules import CLAIM_RULES
from abiforge.model.generated_library import OPERATIONS, SCENARIOS as EDITS
from abiforge.model.identity_fixtures import SCENARIOS as IDENTITIES
from abiforge.run.analysis_equivalence import ROUTES, STATES

_FORMAL = Path(__file__).resolve().parents[1] / "formal"


def _rows(name: str) -> int:
    with (_FORMAL / "fixtures" / name).open(newline="", encoding="utf-8") as table:
        return sum(1 for _ in csv.reader(table)) - 1


def test_the_declared_scope_is_current() -> None:
    text = (_FORMAL / "VERIFICATION_COVERAGE.md").read_text(encoding="utf-8")
    scope = text.split("## Declared scope", 1)[1].split("## Measured runs", 1)[0]
    stated = {
        name: int(now)
        for name, now in re.findall(r"^\| (.+?) \| \d+ \| (\d+) \|$", scope, re.M)
    }
    assert stated == {
        "Finding kinds in total": len(ChangeKind),
        "Kinds with an independent rule": len(CLAIM_RULES),
        "Hidden contract observations": _rows("hidden_contracts.csv"),
        "Bounded records": _rows("bounded_records.csv"),
        "Bounded argument lists": _rows("bounded_calls.csv"),
        "Identity scenarios": len(IDENTITIES),
        "Generated edit operations": len(OPERATIONS),
        "Generated edit scenarios": len(EDITS),
        "Equivalence states": len(STATES),
        "Equivalence route groups": len(ROUTES),
    }
    assert set(CLAIM_RULES) <= {kind.value for kind in ChangeKind}
