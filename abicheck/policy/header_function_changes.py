# SPDX-License-Identifier: Apache-2.0
"""Classify inline API changes against both binary export tables."""

from __future__ import annotations

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.declarations import Function
from ..model.export_index import (
    ExportTableState,
    snapshot_export_names,
    snapshot_export_table_state,
)
from ..model.snapshot import AbiSnapshot
from ..model.surface_facts import is_export_confirmed_absent, is_header_declared

#: A changed qualifier gives an inline member another symbol. An old client
#: carries its own copy of the old one, so only the old side decides.
_QUALIFIER_KINDS = frozenset(
    {
        ChangeKind.FUNC_CV_CHANGED,
        ChangeKind.FUNC_REF_QUAL_CHANGED,
        ChangeKind.FUNC_STATIC_CHANGED,
    }
)
_HEADER_ONLY_API_KINDS = _QUALIFIER_KINDS | frozenset(
    {
        ChangeKind.FUNC_DELETED,
        ChangeKind.FUNC_RETURN_CHANGED,
        ChangeKind.TEMPLATE_RETURN_TYPE_CHANGED,
    }
)


def _header_only(fn: Function | None) -> bool:
    return (
        fn is not None
        and fn.is_inline
        and not fn.is_virtual
        and is_header_declared(fn)
        and is_export_confirmed_absent(fn)
    )


def qualify_header_function_changes(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> None:
    candidates = [
        change
        for change in changes
        if change.kind in _HEADER_ONLY_API_KINDS and change.effective_verdict is None
    ]
    if not candidates or not (old.from_headers and new.from_headers):
        return
    if any(
        (snap.elf is None and snap.pe is None and snap.macho is None)
        or snapshot_export_table_state(snap) is not ExportTableState.READ
        for snap in (old, new)
    ):
        return
    # Include nondefault versions because frozen consumers can depend on them.
    exports = snapshot_export_names(old) | snapshot_export_names(new)
    old_functions, new_functions = old.function_map, new.function_map
    for change in candidates:
        name = change.symbol
        if name in exports or not (
            _header_only(old_functions.get(name))
            and (
                _header_only(new_functions.get(name))
                or (change.kind in _QUALIFIER_KINDS and name not in new_functions)
            )
        ):
            continue
        change.effective_verdict = Verdict.API_BREAK
        change.modulation_rule = f"{change.kind.value}.unexported_header"
        change.modulation_reason = (
            "The binaries confirm the inline declaration has no library export."
        )
