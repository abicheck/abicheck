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

"""Which qualified spellings one side's type map records, by leaf name."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import NamedTuple, Protocol

from ..model import RecordType


class QualifiedSpellings(NamedTuple):
    """The spellings a type map's entries are recorded under."""

    qualified_names: frozenset[str]
    #: Leaf -> every ``name`` or ``qualified_name`` that ends in it.
    by_leaf: Mapping[str, frozenset[str]]


class _Named(Protocol):
    @property
    def name(self) -> str: ...
    @property
    def qualified_name(self) -> str | None: ...


def index_spellings(types: Iterable[_Named]) -> QualifiedSpellings:
    names: set[str] = set()
    qualified: set[str] = set()
    for t in types:
        names.add(t.name)
        if t.qualified_name:
            qualified.add(t.qualified_name)
    by_leaf: dict[str, set[str]] = {}
    for spelling in (names | qualified) - {""}:
        by_leaf.setdefault(spelling.rsplit("::", 1)[-1], set()).add(spelling)
    return QualifiedSpellings(
        frozenset(qualified), {leaf: frozenset(s) for leaf, s in by_leaf.items()}
    )


def qualified_spellings(types: Mapping[str, RecordType]) -> QualifiedSpellings:
    """*types*' index: the one a ``TypeMap`` keeps, else built for this call."""
    kept = getattr(types, "spellings", None)
    return (
        kept
        if isinstance(kept, QualifiedSpellings)
        else index_spellings(types.values())
    )
