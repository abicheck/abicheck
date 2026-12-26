# SPDX-License-Identifier: Apache-2.0
"""A variable's declaration left the headers while its export stayed.

The counterpart of ``declaration_removed_export_kept`` for data. It is a module
of its own because the detector registry grades variables from every detector,
and the function rule reads detector modules that import the registry.
"""

from __future__ import annotations

from ..elf_symbol_filter import VARIABLE_SYMBOL_TYPES, exported_symbol_names
from ..model import AbiSnapshot
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.elf_facts import ElfMetadata
from .edge_query import export_table_covered
from .elf_alias_pairs import pair_elf_aliases

__all__ = ["grade_export_kept", "grade_variable_removed_export_kept"]


def grade_export_kept(change: Change, rule: str) -> None:
    change.effective_verdict = Verdict.API_BREAK
    change.modulation_reason = "declaration_removed_export_kept"
    change.modulation_rule = rule


def grade_variable_removed_export_kept(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """Each ``var_removed`` whose object NEW still exports is a source break. A client reads the object itself, so NEW
    must export one of the same symbol type (data or thread-local) and size: a
    copy relocation takes the size the client was linked with. A client may be
    bound to any version of the name, so each one OLD exports must qualify."""
    removed = [
        change
        for change in changes
        if change.kind is ChangeKind.VAR_REMOVED and change.effective_verdict is None
    ]
    if (
        not removed
        or old.elf is None
        or new.elf is None
        or not export_table_covered(new, "elf")
    ):
        return changes
    new_exports = exported_symbol_names(new.elf, VARIABLE_SYMBOL_TYPES)
    for change in removed:
        if change.symbol in new_exports and _same_object(
            old.elf, new.elf, change.symbol
        ):
            grade_export_kept(change, "var_removed.export_kept")
    return changes


def _same_object(old: ElfMetadata, new: ElfMetadata, symbol: str) -> bool:
    pairs = pair_elf_aliases(old, new, symbol.__eq__)
    return len(pairs) == len(old.symbol_aliases.get(symbol, ())) > 0 and all(
        before.sym_type == after.sym_type and before.size == after.size > 0
        for _, before, after in pairs
    )
