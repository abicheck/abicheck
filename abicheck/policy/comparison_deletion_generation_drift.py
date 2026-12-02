# SPDX-License-Identifier: Apache-2.0
"""Qualify deletion findings against earlier Clang comparison snapshots."""

from __future__ import annotations

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.snapshot import AbiSnapshot
from .generation_drift_demotion import GENERATION_DRIFT_REASON, GENERATION_DRIFT_RULE

_FIX_GENERATION = 108


def qualify_comparison_deletion_drift(
    changes: list[Change],
    old: AbiSnapshot,
    new: AbiSnapshot,
    old_generation: int,
    new_generation: int,
) -> None:
    """Older Clang recorded implicitly deleted defaulted comparisons as callable."""
    if not (
        old_generation < _FIX_GENERATION <= new_generation
        and old.ast_producer == new.ast_producer == "clang"
    ):
        return
    functions = new.function_map
    for change in changes:
        if (
            change.kind is not ChangeKind.FUNC_DELETED
            or change.effective_verdict is not None
        ):
            continue
        current = functions.get(change.symbol)
        if (
            current is None
            or current.name != "operator<=>"
            or not current.is_inline
            or not current.is_deleted
        ):
            continue
        change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
        change.modulation_rule = GENERATION_DRIFT_RULE
        change.modulation_reason = (
            f"{GENERATION_DRIFT_REASON} (older Clang snapshots did not record "
            "implicit deletion of defaulted three-way comparisons)"
        )
