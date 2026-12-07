"""abiforge's public-contract judging: claim relevance and the
resolved-exports expectation."""

from __future__ import annotations

import pytest

from abiforge.model.expect import Expectation
from abiforge.model.finding import EntityClaim, EntityRef, Finding

_SYM = "_ZN3BoxI1WE1fEv"


def _f(relevance: str | None, kind: str = "FUNC_REMOVED_ELF_ONLY") -> Finding:
    return Finding(kind, _SYM, contract_relevance=relevance)


@pytest.mark.parametrize(
    ("relevance", "required", "violated"),
    [
        ("IN_CONTRACT", True, False),
        ("UNKNOWN_UNRESOLVED", True, True),
        ("UNKNOWN_UNPROVEN", True, True),
        (None, True, True),
        ("IN_CONTRACT", False, True),
        ("UNKNOWN_UNRESOLVED", False, False),
        ("OUT_OF_CONTRACT", False, False),
    ],
)
def test_claim_relevance(relevance: str | None, required: bool, violated: bool) -> None:
    claim = EntityClaim(
        EntityRef(_SYM, symbol=_SYM),
        required=required,
        kinds=frozenset({"FUNC_REMOVED_ELF_ONLY"}) if required else frozenset(),
        relevance="IN_CONTRACT",
    )
    assert (claim.violation((_f(relevance),), {}) is not None) is violated


def test_claim_without_relevance_ignores_it() -> None:
    claim = EntityClaim(
        EntityRef(_SYM, symbol=_SYM),
        required=True,
        kinds=frozenset({"FUNC_REMOVED_ELF_ONLY"}),
    )
    for rel in (None, "IN_CONTRACT", "UNKNOWN_UNRESOLVED"):
        assert claim.violation((_f(rel),), {}) is None


@pytest.mark.parametrize(
    ("resolved", "count", "problem"),
    [
        (True, 0, False),
        (True, 3, True),
        (True, None, False),
        (False, 3, False),
    ],
)
def test_resolved_exports(resolved: bool, count: int | None, problem: bool) -> None:
    exp = Expectation(verdict_min="NO_CHANGE", resolved_exports=resolved)
    out = exp.problems("NO_CHANGE", frozenset(), (), count)
    assert any("unresolved" in p for p in out) is problem
