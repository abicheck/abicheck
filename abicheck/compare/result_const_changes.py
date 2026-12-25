# SPDX-License-Identifier: Apache-2.0
"""Reports the results that :mod:`.result_const` proves changed in ``const``.

The spelling comparison drops a ``const`` on the result itself, because the
result returns in the same place with or without it.
"""

from __future__ import annotations

from ..detector_registry import registry
from ..diff_helpers import make_change
from ..model import AbiSnapshot, AccessLevel
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from .finding_identity.ctor_dtor import iter_matched_function_pairs
from .public_surface import reconciled_function_surfaces
from .result_const import became_const, graded
from .slot_types import SlotTypes


@registry.detector("result_const")
def diff_result_const(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    if not (old.from_headers and new.from_headers):
        return []
    types = SlotTypes(old, new)
    changes: list[Change] = []
    for symbol, before, after in iter_matched_function_pairs(
        *reconciled_function_surfaces(old, new), (old, new)
    ):
        if (
            before.return_type == after.return_type
            or AccessLevel.PRIVATE in (before.access, after.access)
            or (now := became_const(types, symbol)) is None
        ):
            continue
        change = make_change(
            ChangeKind.FUNC_RETURN_CHANGED,
            symbol=symbol,
            name=before.name,
            old=before.return_type,
            new=after.return_type,
            entity_id=before.entity_id or after.entity_id,
        )
        changes.append(graded(change, now))
    return changes
