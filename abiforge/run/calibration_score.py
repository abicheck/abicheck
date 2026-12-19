# SPDX-License-Identifier: Apache-2.0
"""Score verdicts and attributed claims independently, including mixed edits."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace

from abiforge.checkers.protocol import Judgement
from abiforge.model.compatibility_basis import Assessment, Obligation
from abiforge.model.config import EvidenceSet
from abiforge.model.exact import Outcome
from abiforge.model.finding import EntityClaim, Finding, kinds_of

_PASS = {"NO_CHANGE", "COMPATIBLE", "COMPATIBLE_WITH_RISK"}
_BLOCK = {"BREAKING", "API_BREAK"}


@dataclass(frozen=True)
class Score:
    broken: bool
    verdict: str
    decision: str
    attribution: tuple[str, ...]
    assessments: tuple[Assessment, ...]

    @property
    def accepted(self) -> bool:
        return self.decision in {"TP", "TN", "limited"} and all(
            item in {"matched", "limited"} for item in self.attribution
        )


def _attribute(claim: EntityClaim, visible: bool, result: Judgement) -> str:
    if not visible:
        if any(claim.entity.matches(f) and f.impact in _BLOCK for f in result.findings):
            return "unsupported"
        return "limited"
    if result.verdict not in _PASS | _BLOCK:
        return "unknown"
    if claim.required:
        # A downgraded diagnostic cannot explain a binary break.
        blocking = tuple(f for f in result.findings if f.impact == "BREAKING")
        return "missed" if claim.violation(blocking, {}) else "matched"
    return "spurious" if claim.violation(result.findings, {}) else "matched"


def score(
    claims: tuple[EntityClaim, ...],
    evidence: EvidenceSet,
    result: Judgement,
    witness: str,
) -> Score:
    """Called only after the independent witness has succeeded on both sides."""
    if not claims:
        raise ValueError("empty calibration contract")
    visible = [c.needs <= evidence.atoms for c in claims]
    positive = any(c.required and seen for c, seen in zip(claims, visible))
    if result.verdict not in _PASS | _BLOCK:
        decision = "unknown"
    elif not positive and not all(visible):
        decision = "unsupported" if result.verdict in _BLOCK else "limited"
    elif positive:
        decision = "TP" if result.verdict == "BREAKING" else "FN"
    else:
        decision = "FP" if result.verdict in _BLOCK else "TN"

    outcomes = tuple(_attribute(c, seen, result) for c, seen in zip(claims, visible))
    assessments = []
    for claim, status in zip(claims, outcomes):
        checker = Outcome("pass")
        if status in {"unknown", "limited"}:
            checker = Outcome("inconclusive", why=status)
        elif status != "matched":
            checker = Outcome("fail", (status,))
        obligation = Obligation(
            "Linux x86-64 binary replacement", claim.why, claim.entity.label, witness
        )
        assessments.append(obligation.assess(oracle_matches=True, checker=checker))
    return Score(
        any(c.required for c in claims),
        result.verdict,
        decision,
        outcomes,
        tuple(assessments),
    )


def metrics(rows: list[Score]) -> dict[str, int]:
    """Counts keep the denominators explicit even in a tiny sample."""
    decisions = Counter(row.decision for row in rows)
    claims = Counter(status for row in rows for status in row.attribution)
    return {
        "cases": len(rows),
        "breaks": sum(row.broken for row in rows),
        "controls": sum(not row.broken for row in rows),
        "limited_breaks": sum(row.broken and row.decision == "limited" for row in rows),
        "risk_verdicts": sum(row.verdict == "COMPATIBLE_WITH_RISK" for row in rows),
        **{
            k: decisions[k]
            for k in ("TP", "TN", "FP", "FN", "limited", "unknown", "unsupported")
        },
        "claims": sum(claims.values()),
        **{
            f"claims_{k}": claims[k]
            for k in (
                "matched",
                "missed",
                "spurious",
                "limited",
                "unknown",
                "unsupported",
            )
        },
    }


def seeded_answers(
    claims: tuple[EntityClaim, ...], evidence: EvidenceSet
) -> dict[str, Judgement]:
    """Mutate a compliant synthetic answer, never the observed checker output."""

    def answer(verdict: str, *rows: Finding) -> Judgement:
        return Judgement(verdict, kinds_of(rows), frozenset(), rows)

    rows = tuple(
        Finding(sorted(c.kinds)[0], c.entity.label, impact="BREAKING")
        for c in claims
        if c.required and c.needs <= evidence.atoms
    )
    reference = answer("BREAKING" if rows else "COMPATIBLE", *rows)
    faults = {
        "reference": reference,
        "always_breaking": replace(reference, verdict="BREAKING"),
        "always_compatible": answer("COMPATIBLE"),
        "always_unknown": answer("REFUSED"),
        "wrong_entity": answer(
            reference.verdict, *(replace(f, symbol="other") for f in rows)
        ),
    }
    if any(c.entity.label == "Row" for c in claims):
        blame = Finding("TYPE_SIZE_CHANGED", "Row", impact="BREAKING")
        faults["all_records_public"] = answer("BREAKING", *rows, blame)
        faults["ignore_pointer_records"] = (
            answer("COMPATIBLE") if any(f.symbol == "Row" for f in rows) else reference
        )
    if any(
        c.entity.label == "read_b" and not c.needs <= evidence.atoms for c in claims
    ):
        faults["missing_means_removed"] = answer(
            "BREAKING", *rows, Finding("FUNC_REMOVED", "read_b", impact="BREAKING")
        )
    return faults
