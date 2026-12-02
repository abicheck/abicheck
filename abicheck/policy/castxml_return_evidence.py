# SPDX-License-Identifier: Apache-2.0
"""Qualify return changes when CastXML kept only its unresolved type tag."""

from __future__ import annotations

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.snapshot import AbiSnapshot


def qualify_castxml_return_spelling(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> None:
    for snapshot, side in ((old, "old_value"), (new, "new_value")):
        if snapshot.ast_producer != "castxml":
            continue
        candidates = [
            change
            for change in changes
            if change.kind is ChangeKind.FUNC_RETURN_CHANGED
            and change.effective_verdict is None
            and getattr(change, side) == "Unimplemented"
        ]
        if not candidates:
            continue
        declarations = snapshot.declarations
        # The producer's fallback tag can also be a real user-defined name.
        if (
            "Unimplemented" in declarations.typedefs
            or any(record.name == "Unimplemented" for record in declarations.types)
            or any(enum.name == "Unimplemented" for enum in declarations.enums)
        ):
            continue
        for change in candidates:
            change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
            change.modulation_rule = "castxml_unresolved_return_spelling"
            change.modulation_reason = (
                "CastXML did not spell one return type. Refresh that operand's "
                "header evidence before deciding whether the return type changed."
            )
