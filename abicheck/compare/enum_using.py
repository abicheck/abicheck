# SPDX-License-Identifier: Apache-2.0
"""Removal of namespace-scope names introduced by an enum using declaration."""

from __future__ import annotations

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.snapshot import AbiSnapshot
from ..model.source_contract_evidence import public_reachability


def _scope_observed(scopes: dict[str, dict[str, str] | None], scope: str) -> bool:
    while True:
        if scope in scopes and scopes[scope] is None:
            return False
        if not scope:
            return True
        scope = scope.rpartition("::")[0]


def removed_enum_imports(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    before, after = old.enum_using_bindings, new.enum_using_bindings
    if before is None or after is None:
        return []
    changes = []
    for scope, original in sorted(before.items()):
        if (
            not original
            or not any(original.values())
            or not _scope_observed(after, scope)
        ):
            continue
        current = after.get(scope) or {}
        for name, target in sorted(original.items()):
            if target and name not in current:
                declared = f"{scope}::{name}" if scope else name
                changes.append(
                    make_change(
                        ChangeKind.CONSTANT_REMOVED,
                        symbol=declared,
                        name=declared,
                        old_value=target,
                        description=f"Public enumerator import removed: {declared} ({target})",
                        **public_reachability(True),
                    )
                )
    return changes
