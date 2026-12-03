# SPDX-License-Identifier: Apache-2.0
"""Changes to names introduced by an enum using declaration."""

from __future__ import annotations

from collections.abc import Callable

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.enum_using_bindings import MEMBER_ACCESS, RECORD_KEY, RECORD_VALUE
from ..model.snapshot import AbiSnapshot
from ..model.source_contract_evidence import public_reachability


def _scope_observed(scopes: dict[str, dict[str, str] | None], scope: str) -> bool:
    while True:
        if scope in scopes and scopes[scope] is None:
            return False
        if not scope:
            return True
        scope = scope.rpartition("::")[0]


def _record_import_changes(
    scope: str,
    original: dict[str, str],
    current: dict[str, str],
    retargeted: Callable[[str, str], bool],
) -> list[Change]:
    changes = []
    for name, binding in sorted(original.items()):
        old_access, _, target = binding.partition(":")
        if old_access not in {"protected", "public"}:
            continue
        declared = f"{scope}::{name}"
        if name not in current:
            changes.append(
                make_change(
                    ChangeKind.CONSTANT_REMOVED,
                    symbol=declared,
                    name=declared,
                    old_value=f"{old_access} {target}",
                    description=f"{old_access.capitalize()} enumerator import removed: {declared}",
                    **public_reachability(True),
                )
            )
            continue
        new_access, _, new_target = current[name].partition(":")
        if new_access not in MEMBER_ACCESS:
            continue
        if MEMBER_ACCESS[new_access] < MEMBER_ACCESS[old_access]:
            description = f"Enumerator import access narrowed: {declared} ({old_access} → {new_access})"
        elif retargeted(target, new_target):
            description = f"Enumerator import changed target: {declared} ({target} → {new_target})"
        else:
            continue
        changes.append(
            make_change(
                ChangeKind.CONSTANT_CHANGED,
                symbol=declared,
                name=declared,
                old_value=f"{old_access} {target}",
                new_value=f"{new_access} {new_target}",
                description=description,
                **public_reachability(True),
            )
        )
    return changes


def enum_import_changes(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    before, after = old.enum_using_bindings, new.enum_using_bindings
    if before is None or after is None:
        return []

    shared_owners: set[str] | None = None

    def retargeted(target: str, replacement: str) -> bool:
        nonlocal shared_owners
        old_owner = target.rpartition("::")[0]
        new_owner = replacement.rpartition("::")[0]
        if old_owner == new_owner:
            return False
        if shared_owners is None:
            # Require both declarations to distinguish retargeting from a rename.
            shared_owners = {
                enum.qualified_name or enum.name for enum in old.declarations.enums
            } & {enum.qualified_name or enum.name for enum in new.declarations.enums}
        return {old_owner, new_owner} <= shared_owners

    changes = []
    for scope, original in sorted(before.items()):
        if (
            not original
            or not any(original.values())
            or not _scope_observed(after, scope)
        ):
            continue
        current = after.get(scope) or {}
        if original.get(RECORD_KEY) == RECORD_VALUE:
            if current.get(RECORD_KEY) == RECORD_VALUE and _scope_observed(
                before, scope
            ):
                changes.extend(
                    _record_import_changes(scope, original, current, retargeted)
                )
            continue
        if current.get(RECORD_KEY) == RECORD_VALUE:
            continue
        for name, target in sorted(original.items()):
            if not target:
                continue
            declared = f"{scope}::{name}" if scope else name
            if name not in current:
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
            elif (
                (replacement := current[name])
                and replacement != target
                and _scope_observed(before, scope)
                and retargeted(target, replacement)
            ):
                changes.append(
                    make_change(
                        ChangeKind.CONSTANT_CHANGED,
                        symbol=declared,
                        name=declared,
                        old_value=target,
                        new_value=replacement,
                        description=f"Public enumerator import changed target: {declared} ({target} → {replacement})",
                        **public_reachability(True),
                    )
                )
    return changes
