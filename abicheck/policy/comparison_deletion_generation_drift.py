# SPDX-License-Identifier: Apache-2.0
"""Qualify deletion findings against earlier Clang comparison snapshots."""

from __future__ import annotations

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.snapshot import AbiSnapshot
from ..model.source_contract_evidence import is_clang_deleted_defaulted_comparison
from ..model.surface_facts import is_export_confirmed_absent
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
        if current is None or not current.is_inline or not current.is_deleted:
            continue
        if is_clang_deleted_defaulted_comparison(current):
            previous = old.function_map.get(change.symbol)
            if (
                previous is None
                or not is_export_confirmed_absent(previous)
                or not is_export_confirmed_absent(current)
            ):
                continue
            detail = (
                "implicit deletion of user-defaulted equality"
                if current.name == "operator=="
                else "implicit deletion of defaulted hidden three-way comparisons"
            )
        elif current.name == "operator<=>" and current.is_hidden_friend is not True:
            detail = "implicit deletion of defaulted three-way comparisons"
        else:
            continue
        change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
        change.modulation_rule = GENERATION_DRIFT_RULE
        change.modulation_reason = (
            f"{GENERATION_DRIFT_REASON} (older Clang snapshots did not record {detail})"
        )
