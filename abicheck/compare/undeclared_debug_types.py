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

"""Changes to the debug types no supplied header declares.

``debug_layout_scope`` restricts the ``dwarf`` detector to the debug types
the headers declare, and the header type model has no entry for the rest, so
giving abicheck headers used to make a private type's change disappear before
any finding existed: ``--contract all`` answered ``NO_CHANGE`` for a pair the
same command without headers called ``BREAKING``. What a contract leaves out is
policy's decision, and it can only decide about a finding that was made.

These types are compared by the same type detectors a binary-only run uses,
over the same layout-only records, so the two runs name a change alike. Each
finding carries ``surface_facts["declared_in_headers"] == "false"``, which
:func:`is_undeclared_debug_type_finding` reads: the ``public`` contract moves
it to the out-of-surface ledger, ``exports`` places it by export reachability,
and ``all`` keeps it.

Two groups stay out:

- a type debug info describes on one side only. Debug info lists the types the
  compiled code uses, so its absence is not evidence of a removal;
- a type a header names under another spelling. castxml drops an inline
  namespace (``ns::S`` for ``ns::v1::S``) and a type the headers only
  forward-declare is known to be opaque. The header side owns both.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, TypeVar

from ..model.dwarf_facts import EnumInfo, StructLayout
from ..model.entities import EnumType
from ..model.stdlib_surface import stdlib_namespaces_excluded
from ..name_classification import is_non_abi_surface_type
from .debug_layout_view import debug_layout_declarations, debug_layout_view

if TYPE_CHECKING:
    from collections.abc import Mapping

    from ..model.change import Change
    from ..model.entities import RecordType
    from ..model.snapshot import AbiSnapshot
    from .debug_layout_view import DebugLayoutView
    from .debug_type_scope import DebugLayoutScope

__all__ = ["diff_undeclared_debug_types", "is_undeclared_debug_type_finding"]

_Layout = TypeVar("_Layout", StructLayout, EnumInfo)

_SURFACE_FACTS = {
    "declared_in_headers": "false",
    "in_public_contract": "false",
    "binary_exported": "unknown",
}


def is_undeclared_debug_type_finding(change: Change) -> bool:
    """Whether *change* is one :func:`diff_undeclared_debug_types` made."""
    return change.surface_facts == _SURFACE_FACTS and change.entity_id is None


def diff_undeclared_debug_types(
    old: AbiSnapshot, new: AbiSnapshot, scope: DebugLayoutScope
) -> list[Change]:
    """Findings for the debug types *scope*, the ``dwarf`` detector's header
    scope for the same pair, leaves out.

    A kind *scope* does not restrict (``None``: no headers declare any) is
    compared in full by that detector and contributes nothing here.
    """
    records, enums = scope
    old_view, new_view = debug_layout_view(old), debug_layout_view(new)
    exclude_stdlib = stdlib_namespaces_excluded(old, new)
    record_names = _changed_outside(
        old_view.records, new_view.records, records, exclude_stdlib
    )
    enum_names = _changed_outside(old_view.enums, new_view.enums, enums, exclude_stdlib)
    if record_names or enum_names:
        named = _header_names_covering(old, record_names | enum_names)
        named |= _header_names_covering(new, record_names | enum_names)
        record_names -= named
        enum_names -= named
    if not record_names and not enum_names:
        return []
    # Function-local: these modules register detectors on import, and this one
    # is imported by a module that must register before them.
    from ..diff_types import _diff_enums, _diff_types, _diff_unions

    before = _layout_only(old, record_names, enum_names)
    after = _layout_only(new, record_names, enum_names)
    changes = [
        *_diff_types(before, after),
        *_diff_enums(before, after),
        *_diff_unions(before, after),
    ]
    for change in changes:
        change.surface_facts = dict(_SURFACE_FACTS)
    return changes


def _changed_outside(
    old: Mapping[str, _Layout],
    new: Mapping[str, _Layout],
    scope: frozenset[str] | None,
    exclude_stdlib: bool,
) -> set[str]:
    """The ABI types outside *scope* both sides describe, differently."""
    if scope is None:
        return set()
    return {
        name
        for name in old.keys() & new.keys()
        if name not in scope
        and old[name] != new[name]
        and not is_non_abi_surface_type(name, exclude_stdlib_namespaces=exclude_stdlib)
    }


def _header_names_covering(snap: AbiSnapshot, names: set[str]) -> set[str]:
    """The *names* one of *snap*'s headers already names.

    Either exactly (only an entity forward-declared on both sides gets here;
    ``debug_layout_scope`` holds every other one), or as the inline-namespace
    spelling of a header type the binary has no other debug type for. The
    latter needs the layouts to agree: a private ``impl::Config`` is not the
    header's ``Config`` for sharing its leaf.
    """
    view = debug_layout_view(snap)
    by_leaf: dict[str, set[str]] = {}
    for name in names:
        by_leaf.setdefault(name.rsplit("::", 1)[-1], set()).add(name)
    covered: set[str] = set()
    headers: list[RecordType | EnumType] = [
        *snap.declarations.types,
        *snap.declarations.enums,
    ]
    for header in headers:
        spelled = header.qualified_name or header.name
        if spelled in names:
            covered.add(spelled)
        if spelled in view.records or spelled in view.enums:
            continue
        covered.update(
            name
            for name in by_leaf.get(spelled.rsplit("::", 1)[-1], ())
            if _drops_scopes_of(spelled, name) and _same_layout(header, name, view)
        )
    return covered


def _drops_scopes_of(spelled: str, name: str) -> bool:
    """Whether *spelled* is *name* with some enclosing scopes left out."""
    segments = iter(name.split("::"))
    return all(part in segments for part in spelled.split("::"))


def _same_layout(
    header: RecordType | EnumType, name: str, view: DebugLayoutView
) -> bool:
    if isinstance(header, EnumType):
        info = view.enums.get(name)
        return info is not None and info.members == {
            m.name: m.value for m in header.members
        }
    record = view.records.get(name)
    return (
        record is not None
        and header.size_bits is not None
        and header.size_bits == record.byte_size * 8
        and [f.name for f in header.fields]
        == [f.name for f in record.fields if not f.is_vptr_member]
    )


def _layout_only(snap: AbiSnapshot, records: set[str], enums: set[str]) -> AbiSnapshot:
    """*snap* reduced to the named debug layouts, as a binary-only dump of
    them would declare it."""
    types, enum_types = debug_layout_declarations(snap, records, enums)
    return type(snap)(
        library=snap.library,
        version=snap.version,
        types=types,
        enums=enum_types,
        elf=snap.elf,
        pe=snap.pe,
        macho=snap.macho,
        platform=snap.platform,
    )
