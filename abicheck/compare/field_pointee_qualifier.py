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

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.execution_cache import memoized
from ..model.identity import EntityId
from .parameter_facts import _pointee_qualifier_delta

__all__ = ["field_pointee_qualifier_change", "field_pointee_qualifier_changed"]


@memoized(maxsize=4096)
def field_pointee_qualifier_changed(old_type: str, new_type: str) -> bool:
    """True when two field type spellings share their indirection depth and
    differ only in a cv-qualifier on a pointed-to/referenced level."""
    delta = _pointee_qualifier_delta(old_type, new_type)
    return delta is not None and bool(delta.added or delta.removed)


def field_pointee_qualifier_change(
    record: str, field: str, old_type: str, new_type: str, *, entity_id: EntityId | None
) -> Change | None:
    """``FIELD_POINTEE_QUALIFIER_CHANGED`` for one matched record or union
    field pair, or ``None`` when its pointee cv-qualification is unchanged.

    The caller walks the matched surface types once (the ``field_qualifiers``
    detector) and owns the ``header_cv`` gate."""
    if not field or not field_pointee_qualifier_changed(old_type, new_type):
        return None
    return make_change(
        ChangeKind.FIELD_POINTEE_QUALIFIER_CHANGED,
        symbol=record,
        name=record,
        detail=field,
        old=old_type,
        new=new_type,
        entity_id=entity_id,
    )
