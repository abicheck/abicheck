# SPDX-License-Identifier: Apache-2.0
"""Compare the constant-evaluation contract of public functions."""

from collections.abc import Mapping

from ..diff_helpers import make_change
from ..model import AccessLevel, Function
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.surface_facts import in_public_contract, is_confirmed_true


def constexpr_removals(
    old_all: Mapping[str, Function], new_all: Mapping[str, Function]
) -> list[Change]:
    changes = []
    # Header-only inline functions need no dynamic export for old callers to
    # rely on their constexpr specifier. Use the public header contract.
    for key, before in old_all.items():
        old_fact = before.constexpr_function_fact
        if old_fact is None or not old_fact.is_present or old_fact.value is not True:
            continue
        after = new_all.get(key)
        if (
            after is None
            or before.access == AccessLevel.PRIVATE
            or not is_confirmed_true(in_public_contract(before))
        ):
            continue
        new_fact = after.constexpr_function_fact
        if new_fact is not None and new_fact.is_present and new_fact.value is False:
            changes.append(
                make_change(
                    ChangeKind.FUNC_CONSTEXPR_REMOVED,
                    symbol=key,
                    name=before.name,
                    old="constexpr",
                    new="ordinary",
                    entity_id=before.entity_id,
                )
            )

    return changes
