# SPDX-License-Identifier: Apache-2.0
"""Grade a recovered deletion by the observed old and new binary exports."""

from __future__ import annotations

from ..compare.export_names import default_export_names
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.snapshot import AbiSnapshot
from ..model.source_contract_evidence import is_recovered_deleted_comparison


def qualify_recovered_comparison_deletion(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> None:
    if new.ast_producer != "castxml":
        return
    candidates = [
        change
        for change in changes
        if change.kind is ChangeKind.FUNC_DELETED and change.effective_verdict is None
    ]
    if not candidates:
        return
    old_exports, new_exports = default_export_names(old), default_export_names(new)
    if old_exports is None or new_exports is None:
        return
    functions = new.function_map
    for change in candidates:
        current = functions.get(change.symbol)
        if (
            current is not None
            and is_recovered_deleted_comparison(current)
            and change.symbol not in old_exports
            and change.symbol not in new_exports
        ):
            change.effective_verdict = Verdict.API_BREAK
            change.modulation_rule = "func_deleted.unexported_header"
            change.modulation_reason = "Both snapshots confirm the recovered deleted comparison has no library export."
