# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors

"""Typedef aliases the new side declares and the old side does not.

``compare.typedefs.diff_typedefs`` reports a removed alias, a changed
target and a version-sentinel rotation, but an alias that only the new side
has used to vanish from the report: there was no ``ChangeKind`` for it. A
new alias is new public API that source can name, so the report states it
(``TYPEDEF_ADDED``, compatible), with the same non-ABI-surface exclusion the
removal direction applies. ADR-096's S1 measurement found these as the
largest single class of unexplained surface differences.

A version-stamped alias whose family the old side already had is the
successor half of a sentinel rotation, when an old stamped alias of that
family is gone, and is not reported. The caller suppresses the whole
direction when the old side carries no type evidence to confirm absence. Only a wholly new
alias is reported here. A new occurrence inside an alias
both sides already have (a colliding group that grew) stays unreported: it
names nothing source could not already name.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..model.change_catalog.kinds import ChangeKind
from ..model.semantic_ir_legacy_adapter import producer_entity_id
from .constants import _group_safe_disambiguator
from .naming_conventions import TYPEDEF_VERSION_STAMP, is_version_stamped_typedef

if TYPE_CHECKING:
    from ..model.change import Change
    from ..model.occurrence import OccurrenceId

__all__ = ["added_typedef_changes"]


def added_typedef_changes(
    old_aliases: Collection[str],
    new_aliases: Mapping[str, Sequence[OccurrenceId]],
    *,
    underlying: Callable[[OccurrenceId], str],
    is_excluded: Callable[[str], bool],
) -> list[Change]:
    """``TYPEDEF_ADDED`` per occurrence of each alias only *new_aliases* has.

    *underlying* renders an occurrence's target type; *is_excluded* is the
    caller's non-ABI-surface predicate (stdlib, compiler-internal names).
    Sorted by alias so the order does not depend on how the map was built.
    """
    changes: list[Change] = []
    old_keys = frozenset(old_aliases)
    # Only an old version-stamped alias the new side no longer has can be a
    # rotation's other half: that is exactly when the removal side emits
    # TYPEDEF_VERSION_SENTINEL.
    rotated_out = frozenset(
        k for k in old_keys - set(new_aliases) if is_version_stamped_typedef(k)
    )
    for alias in sorted(set(new_aliases) - old_keys):
        if is_excluded(alias):
            continue
        if any(
            TYPEDEF_VERSION_STAMP.confirmed(gone, (gone, {alias}))
            for gone in rotated_out
        ):
            # The successor of a version-sentinel rotation, asked in the
            # removal side's own direction (removed alias -> this successor):
            # exactly when that side emits TYPEDEF_VERSION_SENTINEL for it.
            continue
        bare_alias = alias.rsplit("::", 1)[-1]
        qualified_suffix = f" ({alias})" if alias != bare_alias else ""
        occurrences = new_aliases[alias]
        for occurrence in occurrences:
            changes.append(
                make_change(
                    ChangeKind.TYPEDEF_ADDED,
                    symbol=bare_alias,
                    name=bare_alias,
                    new_value=underlying(occurrence),
                    entity_id=producer_entity_id(occurrence.entity_id),
                    disambiguator=_group_safe_disambiguator(
                        occurrence, len(occurrences)
                    ),
                    description=f"Typedef added: {bare_alias}{qualified_suffix}",
                )
            )
    return changes
