# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Demote what an older snapshot listed of an endless specialization chain
(ADR-062 D2 fallback; bug class ``storage.cross_generation_spelling_drift``).

Completing ``future<T>`` can name ``future<future<T>>`` and so on. Before
generation 151 the header frontends followed such a chain to their round limit
and recorded every level; from 151 on they stop where a template sits more than
two levels inside itself, unless a header writes it. An older baseline then
holds classes, members and aliases that the newer snapshot does not.

A stored record does not say whether a header wrote it, so no load-time rewrite
is sound. Comparison annotates the finding instead: only across that boundary,
only for a template that the older side alone has nested that deep, and never
for an exported function.
"""

from __future__ import annotations

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.snapshot import AbiSnapshot
from ..model.specialization_nesting import nesting_depths
from ..model.surface_facts import is_binary_exported
from .generation_drift_demotion import GENERATION_DRIFT_REASON, GENERATION_DRIFT_RULE

__all__ = ["CHAIN_END_GENERATION", "demote_specialization_chain_drift"]

#: The first extractor generation that ends a self-nesting chain itself.
CHAIN_END_GENERATION = 151

_KINDS = frozenset(
    {
        ChangeKind.FUNC_NOEXCEPT_REMOVED,
        ChangeKind.FUNC_REMOVED,
        ChangeKind.INLINE_FUNCTION_REMOVED,
        ChangeKind.INTERNAL_TEMPLATE_LEAKS_VIA_PUBLIC_API,
        ChangeKind.INTERNAL_TYPE_LEAKS_VIA_PUBLIC_API,
        ChangeKind.LAYOUT_UNVERIFIABLE,
        ChangeKind.TYPEDEF_REMOVED,
        ChangeKind.TYPE_BECAME_OPAQUE,
        ChangeKind.TYPE_REMOVED,
    }
)


def _deep_records(snapshot: AbiSnapshot) -> dict[str, frozenset[str]]:
    """``{record: templates it nests three or more levels deep}`` of the
    complete records of *snapshot*."""
    return {
        record.name: deep
        for record in snapshot.declarations.types
        if not record.is_opaque
        and (
            deep := frozenset(
                name for name, depth in nesting_depths(record.name).items() if depth > 2
            )
        )
    }


def _spellings(change: Change, old: AbiSnapshot) -> str | None:
    """The text that names *change*'s subject, ``None`` for one a program can
    link to."""
    function = old.function_map.get(change.symbol)
    if function is None:
        return f"{change.symbol} {change.description}"
    if is_binary_exported(function):
        return None
    types = [function.return_type, *(p.type for p in function.params)]
    return " ".join([change.symbol, change.description, *map(str, types)])


def demote_specialization_chain_drift(
    changes: list[Change],
    old: AbiSnapshot,
    new: AbiSnapshot,
    old_generation: int,
    new_generation: int,
) -> None:
    """Annotate them as ``COMPATIBLE_WITH_RISK`` (see the module docstring)."""
    if not old_generation < CHAIN_END_GENERATION <= new_generation:
        return
    old_deep = _deep_records(old)
    kept = _deep_records(new).keys() if old_deep else ()
    chains = frozenset(
        name for record, deep in old_deep.items() if record not in kept for name in deep
    )
    if not chains:
        return
    for change in changes:
        if change.kind not in _KINDS or change.effective_verdict is not None:
            continue
        text = _spellings(change, old)
        if text is None or not any(
            depth > 1 and name in chains for name, depth in nesting_depths(text).items()
        ):
            continue
        change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
        change.modulation_rule = GENERATION_DRIFT_RULE
        change.modulation_reason = (
            f"{GENERATION_DRIFT_REASON} (old operand extractor generation "
            f"{old_generation or 'unstated'}, new {new_generation}; before generation "
            f"{CHAIN_END_GENERATION} a template that names itself nested in itself "
            "was recorded to an arbitrary depth)"
        )
