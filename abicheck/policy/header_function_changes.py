# SPDX-License-Identifier: Apache-2.0
"""Classify header-only API changes against both binary export tables.

A declaration that is compiled into each consumer and exported by neither
library binds no built client, so a kind whose impact is a binary break grades
as a source break. ``model/header_only_definition`` decides what such a
declaration is. So does the loss of an exported copy no client binds to
(``client_compiled_bodies``); every other declaration keeps the kind's own
verdict.
"""

from __future__ import annotations

from collections.abc import Iterable

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.declarations import Function, Variable
from ..model.export_index import (
    ExportTableState,
    snapshot_export_names,
    snapshot_export_table_state,
)
from ..model.header_only_definition import (
    is_header_only_function,
    is_header_only_variable,
    is_internal_free_function,
    is_internal_variable,
    qualified_source_name,
)
from ..model.snapshot import AbiSnapshot
from .client_compiled_bodies import SYMBOL_LOST_KINDS, ClientCompiledBodies

#: A changed qualifier gives an inline member another symbol. An old client
#: carries its own copy of the old one, so only the old side decides.
_QUALIFIER_KINDS = frozenset(
    {
        ChangeKind.FUNC_CV_CHANGED,
        ChangeKind.FUNC_REF_QUAL_CHANGED,
        ChangeKind.FUNC_STATIC_CHANGED,
    }
)
_FUNCTION_KINDS = _QUALIFIER_KINDS | frozenset(
    {
        ChangeKind.FUNC_DELETED,
        ChangeKind.FUNC_LANGUAGE_LINKAGE_CHANGED,
        ChangeKind.FUNC_PARAMS_CHANGED,
        ChangeKind.FUNC_RETURN_CHANGED,
        ChangeKind.PARAM_POINTER_LEVEL_CHANGED,
        ChangeKind.RETURN_POINTER_LEVEL_CHANGED,
        ChangeKind.TEMPLATE_RETURN_TYPE_CHANGED,
    }
)
_VARIABLE_KINDS = frozenset(
    {
        ChangeKind.VAR_ALIGNMENT_CHANGED,
        ChangeKind.VAR_BECAME_CONST,
        ChangeKind.VAR_LOST_CONST,
        ChangeKind.VAR_TYPE_CHANGED,
    }
)
_HEADER_ONLY_API_KINDS = (
    _FUNCTION_KINDS | _VARIABLE_KINDS | {ChangeKind.CPO_KIND_CHANGED}
)
_Declaration = Function | Variable


_UNEXPORTED = (
    "unexported_header",
    "Both snapshots confirm the header-only declaration has no library export.",
)
_CLIENT_COPY = (
    "client_copy",
    "The old header gave clients the body of this inline function, so each built "
    "program carries its own copy and only a rebuild is affected.",
)


class _Declarations:
    """One side's declarations, by symbol and by qualified source name."""

    def __init__(self, snapshot: AbiSnapshot) -> None:
        self.snapshot = snapshot
        self.functions = snapshot.function_map
        self.variables = snapshot.variable_map
        # Include nondefault versions because frozen consumers can depend on them.
        self.exports = set(snapshot_export_names(snapshot))
        self._named: dict[str, list[_Declaration]] | None = None

    def named(self, name: str) -> list[_Declaration]:
        if self._named is None:
            self._named = {}
            decls: Iterable[_Declaration] = (
                *self.functions.values(),
                *self.variables.values(),
            )
            for decl in decls:
                self._named.setdefault(qualified_source_name(decl), []).append(decl)
        return self._named.get(name, [])

    def header_only(self, decl: _Declaration | None) -> bool:
        if decl is None or isinstance(decl, Function):
            return is_header_only_function(decl)
        return is_header_only_variable(decl, self.snapshot)

    def all_header_only(self, name: str, exports: set[str]) -> bool:
        decls = self.named(name)
        return bool(decls) and all(
            self.header_only(decl) and decl.mangled not in exports for decl in decls
        )


def _is_internal(decl: _Declaration) -> bool:
    if isinstance(decl, Function):
        return is_internal_free_function(decl)
    return is_internal_variable(decl)


def _is_header_only_change(
    change: Change, old: _Declarations, new: _Declarations
) -> bool:
    name = change.symbol
    if change.kind is ChangeKind.CPO_KIND_CHANGED:
        exports = old.exports | new.exports
        return old.all_header_only(name, exports) and new.all_header_only(name, exports)
    maps = (
        (old.variables, new.variables)
        if change.kind in _VARIABLE_KINDS
        else (old.functions, new.functions)
    )
    before, after = (side.get(name) for side in maps)
    if name in old.exports:
        return False
    if before is None:
        # An internal-linkage declaration that became an exported one is
        # reported under the new symbol.
        namesakes = old.named(qualified_source_name(after)) if after else []
        return bool(namesakes) and all(
            _is_internal(decl) and old.header_only(decl) for decl in namesakes
        )
    if not old.header_only(before):
        return False
    if _is_internal(before):
        # The client's copy has a local symbol: nothing the new library
        # exports can replace it. A weak inline copy has no such protection.
        return True
    if name in new.exports:
        return False
    if after is None:
        # A qualifier or the linkage moved the new symbol. Any declaration of
        # the name could be the replacement, so all of them must qualify.
        return change.kind in _QUALIFIER_KINDS or new.all_header_only(
            qualified_source_name(before), new.exports
        )
    return new.header_only(after)


def _export_tables_read(snapshots: Iterable[AbiSnapshot]) -> bool:
    return all(
        (snap.elf is not None or snap.pe is not None or snap.macho is not None)
        and snapshot_export_table_state(snap) is ExportTableState.READ
        for snap in snapshots
    )


def qualify_header_function_changes(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> None:
    """Grade a header-only declaration's binary-break findings ``API_BREAK``."""
    candidates = [
        change
        for change in changes
        if change.kind
        in _HEADER_ONLY_API_KINDS
        | SYMBOL_LOST_KINDS
        | {ChangeKind.SYMBOL_RENAMED_BATCH}
        and change.effective_verdict is None
    ]
    if not candidates or not (old.from_headers and new.from_headers):
        return
    if not _export_tables_read((old, new)):
        return
    before, after = _Declarations(old), _Declarations(new)
    bodies = ClientCompiledBodies(old, after.exports)
    for change in candidates:
        if bodies.lost_only_a_copy(change):
            rule, reason = _CLIENT_COPY
        elif change.kind in _HEADER_ONLY_API_KINDS and _is_header_only_change(
            change, before, after
        ):
            rule, reason = _UNEXPORTED
        else:
            continue
        change.effective_verdict = Verdict.API_BREAK
        change.modulation_rule = f"{change.kind.value}.{rule}"
        change.modulation_reason = reason
