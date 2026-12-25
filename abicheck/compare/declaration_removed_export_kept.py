# SPDX-License-Identifier: Apache-2.0
"""The grade of a function or variable removed from the public headers whose export stays.

A declaration that leaves the public headers is a contract removal, and it is
still reported as ``func_removed`` or ``var_removed`` (silencing it would hide a real contract
change). But when the new library provably still exports the same symbol,
every already-built consumer keeps binding it and runs: only a consumer that
names it stops compiling. That is a source break, so the finding is
graded ``API_BREAK``, not the kind's ``BREAKING`` default.

"Provably" means NEW's export table was read and lists the symbol; an unread
table proves nothing, so every removal keeps BREAKING.
"""

from __future__ import annotations

from ..elf_symbol_filter import (
    FUNCTION_SYMBOL_TYPES,
    VARIABLE_SYMBOL_TYPES,
    exported_symbol_names,
)
from ..model import AbiSnapshot, Function
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.elf_facts import ElfMetadata
from .edge_query import export_table_covered
from .elf_alias_pairs import pair_elf_aliases
from .header_overloads import lost_header_overloads
from .instantiation_replacement import pair_instantiation_replacements
from .parameter_replacement import pair_parameter_replacements

__all__ = [
    "finish_function_changes",
    "grade_declaration_removed_export_kept",
    "grade_variable_removed_export_kept",
]


def grade_declaration_removed_export_kept(
    changes: list[Change], new: AbiSnapshot
) -> list[Change]:
    """*changes* with each ``func_removed`` whose symbol NEW still exports
    graded ``API_BREAK`` (disclosed via ``modulation_reason``, ADR-025 D4.1).

    Mutates the matching changes in place and returns the same list.
    """
    if new.elf is None or not export_table_covered(new, "elf"):
        return changes
    new_exports = exported_symbol_names(new.elf, FUNCTION_SYMBOL_TYPES)
    for change in changes:
        if (
            change.kind is ChangeKind.FUNC_REMOVED
            and change.effective_verdict is None
            and change.symbol in new_exports
        ):
            _grade(change, "func_removed.export_kept")
    return changes


def _grade(change: Change, rule: str) -> None:
    change.effective_verdict = Verdict.API_BREAK
    change.modulation_reason = "declaration_removed_export_kept"
    change.modulation_rule = rule


def grade_variable_removed_export_kept(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """The same for ``var_removed``. A client reads the object itself, so NEW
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
            _grade(change, "var_removed.export_kept")
    return changes


def _same_object(old: ElfMetadata, new: ElfMetadata, symbol: str) -> bool:
    pairs = pair_elf_aliases(old, new, symbol.__eq__)
    return len(pairs) == len(old.symbol_aliases.get(symbol, ())) > 0 and all(
        before.sym_type == after.sym_type and before.size == after.size > 0
        for _, before, after in pairs
    )


def finish_function_changes(
    changes: list[Change],
    old: AbiSnapshot,
    new: AbiSnapshot,
    functions: list[Function],
) -> list[Change]:
    """The functions detector's closing pass: pair provable parameter
    replacements, then grade removals whose export survives."""
    changes.extend(lost_header_overloads(old, new, changes, functions))
    # Grade first: a removal whose export survives is not a replaced
    # instantiation, and pairing skips it.
    graded = grade_declaration_removed_export_kept(
        pair_parameter_replacements(changes, old, new), new
    )
    return pair_instantiation_replacements(
        graded,
        [f.mangled for f in old.declarations.functions],
        [f.mangled for f in new.declarations.functions],
    )
