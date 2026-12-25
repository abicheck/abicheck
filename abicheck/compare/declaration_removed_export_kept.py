# SPDX-License-Identifier: Apache-2.0
"""The grade of a function removed from the public headers whose export stays.

A declaration that leaves the public headers is a contract removal, and it is
still reported as ``func_removed`` (silencing it would hide a real contract
change). But when the new library provably still exports the same symbol,
every already-built consumer keeps binding it and runs: only a consumer that
names the function stops compiling. That is a source break, so the finding is
graded ``API_BREAK``, not the kind's ``BREAKING`` default.

"Provably" means NEW's export table was read and lists the symbol; an unread
table proves nothing, so every removal keeps BREAKING. So does the removal of a
class template's member while the template stays with a layout not proven to be
the old one (``extern template struct A<int>;`` dropped and a field of ``A``
moved): the symbol then works on an object the consumer laid out otherwise. The
same holds for an instance whose deduced return type may be another.
"""

from __future__ import annotations

from ..elf_symbol_filter import FUNCTION_SYMBOL_TYPES, exported_symbol_names
from ..model import AbiSnapshot, Function, source_name_table as keys
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from .aggregate_initialization import lost_aggregate_initialization
from .constructor_replacement import pair_constructor_replacements
from .deduced_returns import deduced_return_may_differ
from .edge_query import export_table_covered
from .header_overloads import lost_header_overloads
from .instantiation_replacement import pair_instantiation_replacements
from .parameter_replacement import pair_parameter_replacements
from .rebuilt_selection import added_list_constructors
from .template_instance_absence import member_owner
from .template_layouts import KeptLayouts

__all__ = ["finish_function_changes", "grade_declaration_removed_export_kept"]


class _UnprovenInstances:
    """The removed template instances whose surviving export may not be what an
    old client calls: the class template of a member stays in the headers with
    no proof that its instances keep their layout, or the return type is deduced
    from a body that changed."""

    def __init__(self, old: AbiSnapshot | None, new: AbiSnapshot) -> None:
        tables = (
            old.cxx_source_names if old is not None else None,
            new.cxx_source_names,
        )
        self._tables = tables
        self._returns = {
            f.mangled: f for f in (old.declarations.functions if old else ())
        }
        layouts = [keys.family_rows(t or {}, keys.TEMPLATE_LAYOUT) for t in tables]
        self._stay = layouts[0].keys() & layouts[1].keys()
        self._kept = KeptLayouts(*tables)

    def may_differ(self, symbol: str) -> bool:
        function = self._returns.get(symbol)
        if function and deduced_return_may_differ(function, *self._tables):
            return True
        if not self._stay or (owner := member_owner(symbol)) is None:
            return False
        return owner.partition("<")[0] in self._stay and not self._kept.keeps(owner)


def grade_declaration_removed_export_kept(
    changes: list[Change], new: AbiSnapshot, old: AbiSnapshot | None = None
) -> list[Change]:
    """*changes* with each ``func_removed`` whose symbol NEW still exports
    graded ``API_BREAK`` (disclosed via ``modulation_reason``, ADR-025 D4.1).

    Mutates the matching changes in place and returns the same list.
    """
    if new.elf is None or not export_table_covered(new, "elf"):
        return changes
    new_exports = exported_symbol_names(new.elf, FUNCTION_SYMBOL_TYPES)
    unproven = _UnprovenInstances(old, new)
    for change in changes:
        if (
            change.kind is ChangeKind.FUNC_REMOVED
            and change.effective_verdict is None
            and change.symbol in new_exports
            and not unproven.may_differ(change.symbol)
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
    changes.extend(lost_header_overloads(old, new, changes, functions))
    changes.extend(lost_aggregate_initialization(old, new))
    changes.extend(added_list_constructors(old, new))
    # Grade first: a removal whose export survives is not a replaced
    # instantiation, and pairing skips it.
    graded = grade_declaration_removed_export_kept(
        pair_constructor_replacements(
            pair_parameter_replacements(changes, old, new), old, new
        ),
        new,
        old,
    )
    return pair_instantiation_replacements(
        graded,
        [f.mangled for f in old.declarations.functions],
        [f.mangled for f in new.declarations.functions],
    )
