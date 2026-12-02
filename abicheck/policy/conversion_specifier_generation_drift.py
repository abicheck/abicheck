# SPDX-License-Identifier: Apache-2.0
"""Qualify a conditional conversion finding when old CastXML facts are ambiguous."""

from __future__ import annotations

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.snapshot import AbiSnapshot
from ..model.source_contract_evidence import CASTXML_CONVERSION_SPECIFIER
from .generation_drift_demotion import GENERATION_DRIFT_REASON, GENERATION_DRIFT_RULE

CONVERSION_SPECIFIER_FIX_GENERATION = 108


def qualify_conversion_specifier_drift(
    changes: list[Change],
    old: AbiSnapshot,
    new: AbiSnapshot,
    old_generation: int,
    new_generation: int,
) -> None:
    """Old line-based facts did not distinguish a keyword from its condition."""
    stale, fresh = (old, new) if old_generation < new_generation else (new, old)
    if (
        not min(old_generation, new_generation)
        < CONVERSION_SPECIFIER_FIX_GENERATION
        <= max(old_generation, new_generation)
        or stale.ast_producer != "castxml"
        or fresh.ast_producer != "castxml"
    ):
        return
    candidates = [
        change
        for change in changes
        if change.kind
        in {ChangeKind.CTOR_EXPLICIT_ADDED, ChangeKind.CTOR_EXPLICIT_REMOVED}
        and change.effective_verdict is None
    ]
    if not candidates:
        return
    recovered = {
        fn.mangled
        for fn in fresh.declarations.functions
        if fn.is_explicit_fact is not None
        and fn.is_explicit_fact.producer == CASTXML_CONVERSION_SPECIFIER
    }
    for change in candidates:
        if change.symbol in recovered:
            change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
            change.modulation_rule = GENERATION_DRIFT_RULE
            change.modulation_reason = (
                f"{GENERATION_DRIFT_REASON} (old CastXML conversion specifier "
                "records keyword presence; refresh the older header snapshot "
                "to distinguish a conditional explicit change from extractor drift)"
            )
