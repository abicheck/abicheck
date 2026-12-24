# SPDX-License-Identifier: Apache-2.0
"""A declaration that uses another template now has not renamed one.

The source graph holds specializations, not templates. When ``f(Alias<int> *)``
becomes ``f(Box<int> *)`` one node goes and one appears in the same place,
which reads as a rename. The header facts know the templates themselves: a
rename needs the old one gone and the new one new.
"""

from __future__ import annotations

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.snapshot import AbiSnapshot
from ..model.specialization_spelling import specialized_template

_RENAMES = frozenset(
    {
        ChangeKind.DECLARATION_RENAMED,
        ChangeKind.DECLARATION_IDENTITY_RECONCILED,
        ChangeKind.DECLARATION_IDENTITY_RECONCILED_UNRESOLVED,
    }
)


def without_template_switches(
    changes: list[Change], old: AbiSnapshot | None, new: AbiSnapshot | None
) -> list[Change]:
    """*changes* without renames between templates that did not come or go."""
    before = (old.class_template_defined if old else None) or {}
    after = (new.class_template_defined if new else None) or {}
    if not before and not after:
        return changes

    def switched(change: Change) -> bool:
        if change.kind not in _RENAMES:
            return False
        source = specialized_template(change.old_value or "")
        target = specialized_template(change.new_value or "")
        if source is None or target is None or source == target:
            return False
        return source in after or target in before

    return [change for change in changes if not switched(change)]
