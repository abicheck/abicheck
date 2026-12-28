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

"""One record change reported under one ``ChangeKind`` by both type tiers.

The header tier (``diff_types*``) labels a record finding with the bare leaf
(``Config``); the debug-layout tier (:mod:`.type_layout_diff`) with the
qualified debug spelling (``lab::Config``). Most of their findings use
different kinds and fold through the registry's ``subsumed_by``
(``finding_dedup._dedup_cross_kind``). The kinds in :data:`RECORD_TWIN_KINDS`
are emitted by *both* tiers, so neither that table nor the exact-text pass can
pair them: the kind is equal and the spelling is not.

Two records are the same one only when their canonical spellings agree: a bare
leaf is bridged only when exactly one record carries it, and an ambiguous one
is spelled by the finding's own entity. Two records that merely share a leaf
name therefore stay two findings.
"""

from __future__ import annotations

from collections.abc import Mapping

from ..diff_helpers import canonicalize_record_symbol
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.identity import EntityId
from .dedup_key import hashable_value

__all__ = ["RECORD_TWIN_KINDS", "ast_qualified_hint", "drop_record_tier_twins"]

#: The kinds both tiers emit for a record. ``old_value``/``new_value`` name the
#: member on each side, so they are the whole transition.
RECORD_TWIN_KINDS: frozenset[ChangeKind] = frozenset(
    {ChangeKind.FIELD_RENAMED, ChangeKind.USED_RESERVED_FIELD}
)


def ast_qualified_hint(c: Change, ambiguous: Mapping[EntityId, str]) -> str | None:
    """The qualified spelling an AST-tier record finding is known by, if any.

    The header tier labels a record finding with its bare leaf. When that leaf
    is shared by several declarations, :func:`record_canonical_names` declines
    to bridge it, so the finding would be unpairable with its DWARF copy
    (``a::Ctx``) and the record would be reported twice. Its own entity names
    the qualified spelling; a producer-stamped ``qualified_name`` takes priority.
    """
    if c.qualified_name is not None:
        return c.qualified_name
    if c.entity_id is not None:
        return ambiguous.get(c.entity_id)
    return None


def drop_record_tier_twins(
    changes: list[Change],
    record_names: Mapping[str, str],
    ambiguous: Mapping[EntityId, str],
) -> list[Change]:
    """Keep one finding per ``(kind, record, old, new)`` of the twin kinds.

    The header-tier finding is kept when there is one: it carries the
    declaration's ``entity_id``. Two header detectors may both report one
    record, of which only one states the qualified name; that one is kept. Two
    declared records are never merged here: their entities differ, and an ODR
    occurrence (``disambiguator``) is part of the key.
    """
    groups: dict[tuple[object, ...], list[Change]] = {}
    for c in changes:
        if c.kind not in RECORD_TWIN_KINDS:
            continue
        record = canonicalize_record_symbol(
            c.symbol, record_names, ast_qualified_hint(c, ambiguous)
        )
        key = (
            c.kind,
            record,
            hashable_value(c.old_value),
            hashable_value(c.new_value),
            c.disambiguator,
        )
        groups.setdefault(key, []).append(c)

    dropped: set[int] = set()
    for group in groups.values():
        kept: dict[EntityId | None, Change] = {}
        for c in group:
            best = kept.setdefault(c.entity_id, c)
            if best.qualified_name is None and c.qualified_name is not None:
                kept[c.entity_id] = c
        if len(kept) > 1:
            kept.pop(None, None)
        survivors = {id(c) for c in kept.values()}
        dropped.update(id(c) for c in group if id(c) not in survivors)
    return [c for c in changes if id(c) not in dropped] if dropped else changes
