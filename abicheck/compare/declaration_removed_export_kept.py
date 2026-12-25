# SPDX-License-Identifier: Apache-2.0
"""The grade of a function removed from the public headers whose export stays.

A declaration that leaves the public headers is a contract removal, and it is
still reported as ``func_removed`` (silencing it would hide a real contract
change). But when the new library provably still exports the same symbol,
every already-built consumer keeps binding it and runs: only a consumer that
names the function stops compiling. That is a source break, so the finding is
graded ``API_BREAK``, not the kind's ``BREAKING`` default.

"Provably" means NEW's export table was read and lists the symbol; an unread
table proves nothing, so every removal keeps BREAKING.
"""

from __future__ import annotations

from ..elf_symbol_filter import FUNCTION_SYMBOL_TYPES, exported_symbol_names
from ..model import AbiSnapshot, Function
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from .aggregate_initialization import lost_aggregate_initialization
from .constructor_replacement import pair_constructor_replacements
from .edge_query import export_table_covered
from .header_overloads import lost_header_overloads
from .hidden_friend import finish_friend_changes
from .instantiation_replacement import pair_instantiation_replacements
from .parameter_replacement import pair_parameter_replacements
from .reexported_names import drop_moved_inline_removals
from .short_names import drop_renamed_slots

__all__ = ["finish_function_changes", "grade_declaration_removed_export_kept"]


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
            change.effective_verdict = Verdict.API_BREAK
            change.modulation_reason = "declaration_removed_export_kept"
            change.modulation_rule = "func_removed.export_kept"
    return changes


def finish_function_changes(
    changes: list[Change],
    old: AbiSnapshot,
    new: AbiSnapshot,
    functions: list[Function],
) -> list[Change]:
    """The functions detector's closing pass: pair provable parameter
    replacements, then grade removals whose export survives."""
    changes = finish_friend_changes(
        drop_renamed_slots(drop_moved_inline_removals(changes, old, new), old, new),
        old,
        new,
    )
    changes.extend(lost_header_overloads(old, new, changes, functions))
    changes.extend(lost_aggregate_initialization(old, new))
    # Grade first: a removal whose export survives is not a replaced
    # instantiation, and pairing skips it.
    graded = grade_declaration_removed_export_kept(
        pair_constructor_replacements(
            pair_parameter_replacements(changes, old, new), old, new
        ),
        new,
    )
    return pair_instantiation_replacements(
        graded,
        [f.mangled for f in old.declarations.functions],
        [f.mangled for f in new.declarations.functions],
    )
