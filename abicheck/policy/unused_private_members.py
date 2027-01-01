# SPDX-License-Identifier: Apache-2.0
"""Changes to a private member no consumer's code can depend on.

A private nested type, typedef, static or inline method that no public
declaration, inline body, friend or by-value member of the old headers refers
to is written in no consumer and compiled into none, so the old headers alone
place a change to it outside the public surface (ADR-024 D3).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..compare.declared_scopes import function_name
from ..compare.mingw_abi import mingw_cxx
from ..model.export_index import (
    all_export_names,
    build_raw_export_index_from_elf,
    build_raw_export_index_from_macho,
    build_raw_export_index_from_pe,
    platform_export_read,
)
from ..model.export_read import ExportReadState
from ..model.semantic_ir_legacy_adapter import render_display_name_or_leaf
from ..model.source_name_table import (
    CONSTRUCTOR,
    SCOPE_NAMES_MODELLED,
    UNUSED_PRIVATE,
    family_rows,
)
from ..model.vocabulary import AccessLevel

if TYPE_CHECKING:
    from ..model import Function
    from ..model.change import Change
    from ..model.snapshot import AbiSnapshot

__all__ = ["UnusedPrivateMembers", "unused_private_members"]


#: Changes to an enumeration's values, not to its size or signedness.
_ENUMERATOR_KINDS = frozenset(
    {
        "enum_last_member_value_changed",
        "enum_member_added",
        "enum_member_removed",
        "enum_member_renamed",
        "enum_member_value_changed",
    }
)


@dataclass(frozen=True)
class UnusedPrivateMembers:
    """The old side's private members that no consumer's code refers to."""

    #: Scope-qualified names of nested types and typedefs.
    types: frozenset[str] = frozenset()
    #: Mangled names of non-virtual functions and variables without an export.
    symbols: frozenset[str] = frozenset()
    #: Enumerations that a private data member stores but no code reads.
    values: frozenset[str] = frozenset()
    #: Private constructors that only their own class's bodies can call, and
    #: the classes whose every ``mutable`` member only those bodies can write.
    constructors: frozenset[str] = frozenset()
    mutable_owners: frozenset[str] = frozenset()

    def concerns(self, change: Change) -> bool:
        if change.symbol in self.symbols:
            return True
        # The headers that hold every such use still compile.
        if change.kind.value == "ctor_explicit_added":
            return change.symbol in self.constructors
        if change.entity_id is None:
            return False
        name = render_display_name_or_leaf(change.entity_id)
        if change.kind.value == "field_lost_mutable" and name in self.mutable_owners:
            return True
        if name in self.values:
            return change.kind.value in _ENUMERATOR_KINDS
        while name not in self.types:
            name, separator, _ = name.rpartition("::")
            if not separator:
                return False
        return True


def _unlinkable(snap: AbiSnapshot, symbols: set[str]) -> frozenset[str]:
    """*symbols* that the binary provably lacks and no vtable slot holds."""
    if not symbols:
        return frozenset()
    if snap.elf is not None:
        index = build_raw_export_index_from_elf(snap.elf)
        if platform_export_read(snap.elf, index) is not ExportReadState.COMPLETE:
            return frozenset()
    elif snap.macho is not None:
        index = build_raw_export_index_from_macho(snap.macho)
        if platform_export_read(snap.macho, index) is not ExportReadState.COMPLETE:
            return frozenset()
    elif snap.pe is not None and mingw_cxx(snap):
        index = build_raw_export_index_from_pe(snap.pe)
    else:
        return frozenset()
    virtual = {
        function.mangled
        for function in snap.declarations.functions
        # An overrider need not be written ``virtual``.
        if function.is_virtual or function.is_pure_virtual
    }
    return frozenset(symbols - all_export_names(index) - virtual)


def _constructed_class(function: Function) -> str | None:
    owner, _, leaf = function_name(function).rpartition("::")
    return owner if leaf == CONSTRUCTOR else None


def unused_private_members(snap: AbiSnapshot) -> UnusedPrivateMembers:
    table = snap.cxx_source_names or {}
    if SCOPE_NAMES_MODELLED not in table:
        return UnusedPrivateMembers()
    names: dict[str, set[str]] = {
        kind: set() for kind in ("type", "symbol", "values", "closed")
    }
    for row in family_rows(table, UNUSED_PRIVATE):
        kind, _, name = row.partition(" ")
        if kind in names:
            names[kind].add(name)
    return UnusedPrivateMembers(
        types=frozenset(names["type"]),
        symbols=_unlinkable(snap, names["symbol"]),
        values=frozenset(names["values"]),
        constructors=frozenset(
            function.mangled
            for function in snap.declarations.functions
            if function.access == AccessLevel.PRIVATE
            and _constructed_class(function) in names["closed"]
        ),
        mutable_owners=frozenset(
            name
            for record in snap.declarations.types
            if (name := record.qualified_name or record.name) in names["closed"]
            and all(
                member.access == AccessLevel.PRIVATE
                for member in record.fields
                if member.is_mutable
            )
        ),
    )
