# SPDX-License-Identifier: Apache-2.0
"""The Lean export selects model witnesses before any native build."""

from __future__ import annotations

import itertools
from pathlib import Path

import pytest

from abiforge.checkers.array_address import address_assertion
from abiforge.model.array_address import WITNESSES, address_witnesses
from abiforge.model.compatibility_basis import Obligation
from abiforge.model.exact import Outcome
from abiforge.model.finding import Finding


def test_address_basis_preserves_only_the_named_faults() -> None:
    # Derive ground truth by comparing addresses, independently of the export.
    states = list(itertools.product((False, True), (False, True), (2, 3, 4)))
    domain = list(itertools.product(states, repeat=2))

    def detected(pairs):
        faults = set()
        for old, new in pairs:
            changed = any(old[1] + i * old[2] != new[1] + i * new[2] for i in range(4))
            if changed != (old[1] != new[1]):
                faults.add("ignoreStride")
            if changed != (old[2] != new[2]):
                faults.add("ignoreOffset")
            if changed and old[0] != new[0]:
                faults.add("missOnlyWhenSignednessChanges")
        return faults

    pairs = address_witnesses()
    assert len(pairs) == 2
    assert set(pairs) <= set(domain)
    assert detected(pairs) == {"ignoreStride", "ignoreOffset"}
    assert all(len(detected([pair])) == 1 for pair in pairs)
    assert detected(domain) - detected(pairs) == {"missOnlyWhenSignednessChanges"}


@pytest.mark.parametrize(
    "rows",
    [
        "0,2,1,2",
        "0,2,1,2\n0,2,1,2",
        "0,2,1,2\n0,2,1,3",
        "0,2,1,2\n0,2,0,5",
        "0,2,2,2\n0,2,0,3",
    ],
)
def test_invalid_schedule_rejected_before_compilation(
    tmp_path: Path, rows: str
) -> None:
    source = tmp_path / "basis.csv"
    source.write_text(WITNESSES.read_text().splitlines()[0] + "\n" + rows)
    with pytest.raises(ValueError):
        address_witnesses(source)


def test_address_projection_requires_both_members_and_correct_units() -> None:
    base = (False, False, 2)
    change = address_assertion(base, (False, True, 2))
    tag = Finding(
        "TYPE_FIELD_OFFSET_CHANGED",
        "Row",
        field_name="tag",
        old_value="0",
        new_value="8",
    )
    sibling = Finding(
        "TYPE_FIELD_OFFSET_CHANGED",
        "Row",
        field_name="sibling",
        old_value="8",
        new_value="0",
    )
    assert change.judge((sibling, tag)).status == "pass"
    for partial in [(tag,), (sibling,), (tag, tag), (sibling, tag, tag)]:
        assert change.judge(partial).status == "fail"
    size = address_assertion(base, (False, False, 3))
    assert (
        size.judge(
            (Finding("TYPE_SIZE_CHANGED", "Row", old_value="2", new_value="3"),)
        ).status
        == "fail"
    )
    assert (
        size.judge(
            (Finding("TYPE_SIZE_CHANGED", "Row", old_value="16", new_value="24"),)
        ).status
        == "pass"
    )
    assert address_assertion(base, base).judge((tag,)).status == "fail"


@pytest.mark.parametrize(
    ("observed", "checker", "result"),
    [
        (None, Outcome("pass"), "unknown"),
        (True, Outcome("inconclusive"), "unknown"),
        (False, Outcome("pass"), "oracle-conflict"),
        (True, Outcome("fail"), "fail"),
        (True, Outcome("pass"), "pass"),
    ],
)
def test_assessment_preserves_independent_evidence(observed, checker, result):
    rule = Obligation("C API", "call", "f", "compiled consumer")
    assessment = rule.assess(oracle_matches=observed, checker=checker)
    assert assessment.status == result
    assert assessment.checker == checker
    assert assessment.oracle_matches is observed
