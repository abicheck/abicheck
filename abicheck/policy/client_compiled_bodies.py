# SPDX-License-Identifier: Apache-2.0
"""Whether a lost export was only the library's copy of an inline function.

A program that calls an inline function compiles its own copy of the body, and
the library exports the copy its own code needed. Losing that symbol unbinds
nobody: the built program runs, and only its next build misses the name.

``source_name_table.CLIENT_BODY`` records the functions this holds for. Neither
``is_inline`` nor a weak symbol proves it, because ``extern template``,
``gnu_inline`` and an ``inline`` declaration without a body all leave the client
importing the library's copy; a snapshot without the rows decides nothing.
"""

from __future__ import annotations

from ..compare.scope_lookup import batch_member_names
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Function
from ..model.name_decoration.itanium_structors import (
    names_destructor,
    sibling_spellings,
)
from ..model.snapshot import AbiSnapshot
from ..model.source_name_table import CLIENT_BODY, MODULE_EXPORT, family_rows
from ..model.surface_facts import is_export_confirmed_absent

__all__ = ["SYMBOL_LOST_KINDS", "ClientCompiledBodies"]

#: Kinds that say the old symbol is gone. A change that keeps the symbol is not
#: here: the library's new copy can then replace the client's old one.
SYMBOL_LOST_KINDS = frozenset(
    {
        ChangeKind.FUNC_CV_CHANGED,
        ChangeKind.FUNC_PARAMS_CHANGED,
        ChangeKind.FUNC_REF_QUAL_CHANGED,
        ChangeKind.FUNC_REMOVED,
        ChangeKind.FUNC_REMOVED_ELF_ONLY,
        ChangeKind.PARAM_POINTER_LEVEL_CHANGED,
    }
)


class ClientCompiledBodies:
    """The functions whose body *old*'s headers gave to every client."""

    def __init__(self, old: AbiSnapshot, new_exports: set[str]) -> None:
        table = old.cxx_source_names or {}
        # The importer of a named module can leave a body to the module's unit,
        # and a PE client can import an inline member.
        usable = old.pe is None and not family_rows(table, MODULE_EXPORT)
        self._symbols = family_rows(table, CLIENT_BODY) if usable else {}
        self._functions = old.function_map
        self._new_exports = new_exports
        self._named: dict[str, list[Function]] | None = None

    def lost_only_a_copy(self, change: Change) -> bool:
        if change.kind is ChangeKind.SYMBOL_RENAMED_BATCH:
            return self._batch_lost_only_copies(change)
        return change.kind in SYMBOL_LOST_KINDS and self._is_lost_copy(change.symbol)

    def _batch_lost_only_copies(self, batch: Change) -> bool:
        """Whether each renamed function had no export or only a copy: the
        roll-up of losses is no worse than the losses."""
        if not self._symbols:
            return False
        if self._named is None:
            self._named = {}
            for function in self._functions.values():
                for name in batch_member_names(function):
                    self._named.setdefault(name, []).append(function)
        members = [self._named.get(n) for n in (batch.old_value or "").split(", ")]
        return all(members) and all(
            is_export_confirmed_absent(function) or self._is_lost_copy(function.mangled)
            for member in members
            for function in member or ()
        )

    def _is_lost_copy(self, symbol: str) -> bool:
        if symbol in self._new_exports:
            return False
        # Clang names one variant of a constructor or destructor; a program
        # that calls another one compiles that one too.
        spellings = {symbol, *sibling_spellings(symbol)}
        if spellings.isdisjoint(self._symbols):
            return False
        known = [fn for s in spellings if (fn := self._functions.get(s)) is not None]
        # The library's vtable, not the client, picks the body of a virtual.
        # A constructor is never one, so it needs no declaration to say so.
        if not known:
            return len(spellings) > 1 and not names_destructor(symbol)
        return not any(fn.is_virtual for fn in known)
