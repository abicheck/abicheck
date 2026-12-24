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

"""Pair C++ artifact exports that one side lists but does not describe.

One C++ structor becomes several Itanium symbols (``C1``/``C2``,
``D0``/``D1``/``D2``). A compiler that emits two of them as aliases gives DWARF
one concrete instance under one of the names, and which name depends on the
compiler and on the class (a new virtual base splits the pair). The snapshot
then holds one declaration although its export table lists both symbols.

A plain name join reads the other side's ``C1`` as added or removed while both
libraries export it. The export table decides: a variant the other side
exports, whose sibling variant that side declares, is the same declaration
under its second symbol. A variant missing from the table stays missing.

Class metadata (``_ZTV``, ``_ZTI``, ``_ZTS``, ``_ZTT``, ``_ZGV``) has the same
shape. A dump without debug information records each such export as a variable.
A debug-backed dump leaves them to the vtable and RTTI facts and records none.
The record of one side then reads as added or removed against the other.

This works on stored snapshots too, because it reads only their export tables.
"""

from __future__ import annotations

from collections.abc import Container, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING

from ..model.cxx_artifact_symbols import is_cxx_metadata_export
from ..model.identity import with_mangled_name
from ..model.name_decoration import itanium_structors
from ..model.surface_facts import is_export_table_only_record

if TYPE_CHECKING:
    from ..model import Function, Variable

__all__ = ["admit_exported_metadata", "admit_exported_variants"]


def admit_exported_variants(
    old: dict[str, Function],
    new: dict[str, Function],
    old_exported: Container[str],
    new_exported: Container[str],
) -> tuple[dict[str, Function], dict[str, Function]]:
    """Both surfaces, each with the exported variants only the other one names."""
    return _admit(new, old, old_exported), _admit(old, new, new_exported)


def _admit(
    src: Mapping[str, Function], dst: dict[str, Function], exported: Container[str]
) -> dict[str, Function]:
    wanted = {
        key: structor.family
        for key in src.keys() - dst.keys()
        if key in exported and (structor := itanium_structors.decode(key)) is not None
    }
    if not wanted:
        return dst
    siblings: dict[tuple[str, str, str], Function] = {}
    for key, function in dst.items():
        structor = itanium_structors.decode(key)
        if structor is not None:
            siblings.setdefault(structor.family, function)
    # Every variant of one family has the same source signature, so any
    # described sibling states what this symbol's declaration is.
    return dst | {
        key: replace(
            siblings[family],
            mangled=key,
            entity_id=with_mangled_name(siblings[family].entity_id, key),
        )
        for key, family in wanted.items()
        if family in siblings
    }


def admit_exported_metadata(
    old: dict[str, Variable],
    new: dict[str, Variable],
    old_exported: Container[str],
    new_exported: Container[str],
) -> tuple[dict[str, Variable], dict[str, Variable]]:
    """Both variable surfaces, each with the class metadata it exports unnamed.

    The record states only that the symbol is exported, which the other
    table confirms, so the record itself is the peer. Sizes and contents are
    compared from the two ELF tables by their own detectors.
    """

    def admit(
        src: Mapping[str, Variable], dst: dict[str, Variable], exported: Container[str]
    ) -> dict[str, Variable]:
        return dst | {
            key: record
            for key, record in src.items()
            if key not in dst
            and is_cxx_metadata_export(key)
            and is_export_table_only_record(record)
            and key in exported
        }

    return admit(new, old, old_exported), admit(old, new, new_exported)
