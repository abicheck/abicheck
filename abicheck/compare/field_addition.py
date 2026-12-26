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

"""Which ``ChangeKind`` an added record field gets.

An appended field is ``TYPE_FIELD_ADDED_COMPATIBLE`` only for a concrete
struct known to own no vtable and no virtual base. A dependent template
pattern has no fixed layout, so record the addition as
``TYPE_FIELD_ADDED`` (breaking). The compatible kind also lets
``diff_filtering`` drop the struct's accompanying size change, so claiming it
on evidence that could not see polymorphism turns a real break into a pass.

What counts as "could not see" is the producer's own statement:

* ``UNSUPPORTED`` — the producer cannot capture vtables at all (PDB layout).
* ``FAILED`` — extraction was attempted and failed.
* ``PARTIAL`` with no entries — known-incomplete DWARF coverage.

``NOT_COLLECTED`` is deliberately *not* in that set: it is also what a
typed-API ``RecordType`` that omits ``vtable=`` resolves to, and what the
flat-C debug-layout producer emits, both meaning "no virtuals"
(``compare/vtable_evidence.py`` records the reverted attempt to gate on it).
A confirmed ``is_standard_layout``/``is_trivially_copyable`` trait still
proves non-polymorphism on its own, as in ``diff_layout``.
"""

from __future__ import annotations

from ..diff_helpers import make_change
from ..model.availability import FactStatus
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.entities import RecordType
from ..model.fact import fact_confirmed_true, resolved_fact_value

_UNSEEN = frozenset({FactStatus.UNSUPPORTED, FactStatus.FAILED})


def new_field_change_kind(t_new: RecordType) -> ChangeKind:
    """Reserve the compatible kind for concrete, non-polymorphic structs."""
    if t_new.kind != "struct" or t_new.is_template_pattern:
        return ChangeKind.TYPE_FIELD_ADDED
    facts = (t_new.vtable_fact, t_new.virtual_bases_fact)
    if any(resolved_fact_value(f, []) for f in facts):
        return ChangeKind.TYPE_FIELD_ADDED
    unseen = any(
        f is not None
        and (f.status in _UNSEEN or (f.status is FactStatus.PARTIAL and not f.value))
        for f in facts
    )
    if unseen and not (
        fact_confirmed_true(t_new.is_standard_layout_fact)
        or fact_confirmed_true(t_new.is_trivially_copyable_fact)
    ):
        return ChangeKind.TYPE_FIELD_ADDED
    return ChangeKind.TYPE_FIELD_ADDED_COMPATIBLE


def shown_member_changes(name: str, old: RecordType, new: RecordType) -> list[Change]:
    """The members of a record the old header only declared.

    No consumer held one by value, so its members, bases and virtual functions
    are new facts and not changes to a layout anybody compiled in. A union's
    members are the union detector's.
    """
    if new.is_union:
        return []
    return [
        make_change(
            ChangeKind.TYPE_FIELD_ADDED_COMPATIBLE,
            symbol=name,
            name=name,
            detail=field.name,
            field_name=field.name,
            entity_id=old.entity_id or new.entity_id,
        )
        for field in new.fields
    ]
