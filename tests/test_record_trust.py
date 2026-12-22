# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import pytest

from abicheck.policy.assurance_scope import Obligation, conclude, field_scope


@pytest.mark.parametrize("targets", [(), ("x",), ("x", "y"), ("", "")])
def test_incomplete_targets_cannot_attest_fields(targets):
    trust = field_scope("R", targets, (Obligation("a", "verified", True),))
    assert trust["target"] is None
    assert trust["fields"] == []
    assert "whole_library_compatibility" in trust["unverified"]


@pytest.mark.parametrize(
    "status,conclusion",
    [
        ("assumed", "unknown"),
        ("observed", "unknown"),
        ("verified", "preserved"),
        ("proved", "preserved"),
        ("unknown", "unknown"),
        ("conflict", "conflict"),
    ],
)
def test_status_is_preserved_separately_from_release_policy(status, conclusion):
    checks = (Obligation("x", status, True),)
    trust = field_scope("R", ("linux", "linux"), checks)
    assert trust["schema"] == 1
    assert trust["fields"] == [{"field": "x", "status": status, "preserved": True}]
    assert len(trust["observations"]) == 4
    assert "sysv_lp64" in trust["assumed"]
    assert conclude(frozenset({"x"}), checks) == conclusion
