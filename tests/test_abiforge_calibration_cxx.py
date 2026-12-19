# SPDX-License-Identifier: Apache-2.0
"""Check the entity scope independently of the C++ frontend."""

from abiforge.model.finding import Finding
from abiforge.run.calibration_cxx import template_pair, virtual_pair


def test_virtual_reorder_requires_class_and_both_distinct_slots() -> None:
    claims = virtual_pair(True).claims
    findings = tuple(
        Finding("TYPE_VTABLE_CHANGED", name, impact="BREAKING")
        for name in ("Channel", "_ZN7Channel5firstEv", "_ZN7Channel6secondEv")
    )
    assert all(c.violation(findings, {}) is None for c in claims)
    for omitted in findings:
        rest = tuple(f for f in findings if f != omitted)
        assert [c.entity.label for c in claims if c.violation(rest, {})] == [
            omitted.symbol
        ]
        assert any(c.violation((omitted,), {}) for c in virtual_pair(False).claims)


def test_nested_layout_requires_the_outer_record() -> None:
    changed = Finding(
        "TYPE_FIELD_OFFSET_CHANGED", "Packet", field_name="tail", impact="BREAKING"
    )
    inner_only = Finding("TYPE_SIZE_CHANGED", "Box<int>", impact="BREAKING")
    assert template_pair(True).claim.violation((changed,), {}) is None
    assert template_pair(True).claim.violation((inner_only,), {})
    assert template_pair(False).claim.violation((changed,), {})
