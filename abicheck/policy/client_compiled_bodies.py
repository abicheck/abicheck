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

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.name_decoration.itanium_structors import (
    names_destructor,
    sibling_spellings,
)
from ..model.snapshot import AbiSnapshot
from ..model.source_name_table import CLIENT_BODY, MODULE_EXPORT, family_rows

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

    def lost_only_a_copy(self, change: Change) -> bool:
        symbol = change.symbol
        if change.kind not in SYMBOL_LOST_KINDS or symbol in self._new_exports:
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
