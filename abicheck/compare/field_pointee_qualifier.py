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

"""A struct/union field whose type keeps its indirection but gains or loses
const/volatile behind the pointer or reference (``char *model`` ->
``const char *model``).

Size, alignment and offset are unchanged, so ``TYPE_FIELD_TYPE_CHANGED``
deliberately ignores the difference (``cv_qualifiers_only_differ``). Source
code breaks in both directions: a gained qualifier rejects
``char *p = s.model;``, a lost one rejects ``s.model = const_ptr;``. A
by-value qualifier change (the field itself becoming const) is a different
fact, reported by ``FIELD_BECAME_CONST`` and its siblings.

The caller gates on the ``header_cv`` fact family exactly as the field
qualifier detector does: a snapshot whose cv spellings are stale must not
manufacture a qualifier change from a tool upgrade.
"""

from __future__ import annotations

from ..diff_helpers import lookup_matched_type, make_change
from ..diff_types_surface import surface_type_maps
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.snapshot import AbiSnapshot
from .parameter_facts import _pointee_qualifier_delta

__all__ = ["field_pointee_qualifier_changes", "field_pointee_qualifier_changed"]


def field_pointee_qualifier_changed(old_type: str, new_type: str) -> bool:
    """True when two field type spellings share their indirection depth and
    differ only in a cv-qualifier on a pointed-to/referenced level."""
    delta = _pointee_qualifier_delta(old_type, new_type)
    return delta is not None and bool(delta.added or delta.removed)


def field_pointee_qualifier_changes(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """``FIELD_POINTEE_QUALIFIER_CHANGED`` for every matched record or union
    field pair whose pointee cv-qualification changed."""
    changes: list[Change] = []
    old_map, new_map = surface_type_maps(old, new)
    for t_old in old_map.values():
        t_new = lookup_matched_type(old_map, new_map, t_old)
        if t_new is None:
            continue
        new_fields = {f.name: f for f in t_new.fields}
        entity_id = t_old.entity_id or t_new.entity_id
        for f_old in t_old.fields:
            f_new = new_fields.get(f_old.name)
            if f_new is None or not f_old.name:
                continue
            if not field_pointee_qualifier_changed(f_old.type, f_new.type):
                continue
            changes.append(
                make_change(
                    ChangeKind.FIELD_POINTEE_QUALIFIER_CHANGED,
                    symbol=t_old.name,
                    name=t_old.name,
                    detail=f_old.name,
                    old=f_old.type,
                    new=f_new.type,
                    entity_id=entity_id,
                )
            )
    return changes
