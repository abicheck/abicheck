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

"""Class-template patterns that one measured instance stands for.

A pattern has no layout, so a member it gains is graded as if it moved
something. When the members name no template parameter, every instance is laid
out alike: ``template <class T> struct Host { struct Rec { long a; char b; }; };``
gives each ``Host<X>::Rec`` the same bytes. An instance that both releases
measured then says exactly what the edit did, and the pattern adds nothing.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from ..model.entities import RecordType
from ..model.export_entity_name import strip_template_args
from ..model.fact import resolved_fact_value

__all__ = ["pattern_needed"]

_Members = tuple[tuple[tuple[str, str], ...], tuple[str, ...]]


def _name(record: RecordType) -> str:
    return record.qualified_name or record.name


def _members(record: RecordType) -> _Members:
    bases: list[str] = resolved_fact_value(record.bases_fact, [])
    return tuple((f.name, f.type) for f in record.fields), tuple(bases)


def _stands_for(types: Iterable[RecordType]) -> dict[str, set[str]]:
    """Per pattern, the measured instances that have its very members."""
    patterns: dict[str, _Members] = {}
    instances: list[RecordType] = []
    for record in types:
        if record.is_template_pattern:
            patterns.setdefault(_name(record), _members(record))
        elif record.size_bits is not None and "<" in _name(record):
            instances.append(record)
    found: dict[str, set[str]] = {}
    for record in instances:
        pattern = strip_template_args(_name(record))
        # Without a member, the record would vouch for an empty pattern only.
        if record.fields and patterns.get(pattern) == _members(record):
            found.setdefault(pattern, set()).add(_name(record))
    return found


def pattern_needed(
    old: Iterable[RecordType], new: Iterable[RecordType], comparable: bool
) -> Callable[[RecordType], bool]:
    """Whether a record takes part in the comparison: every concrete one, and
    a pattern when both dialects list patterns (*comparable*) and no instance
    measured in both releases stands for it."""
    before, after = _stands_for(old), _stands_for(new)
    covered = {name for name, seen in before.items() if seen & after.get(name, set())}
    return lambda record: (
        not record.is_template_pattern or (comparable and _name(record) not in covered)
    )
