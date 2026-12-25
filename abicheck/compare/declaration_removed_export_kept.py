# SPDX-License-Identifier: Apache-2.0
"""The grade of a function removed from the public headers whose export stays.

A declaration that leaves the public headers is a contract removal, and it is
still reported as ``func_removed`` (silencing it would hide a real contract
change). But when the new library provably still exports the same symbol,
every already-built consumer keeps binding it and runs: only a consumer that
names the function stops compiling. That is a source break, so the finding is
graded ``API_BREAK``, not the kind's ``BREAKING`` default.

"Provably" means NEW's export table was read and lists the symbol; an unread
table proves nothing, so every removal keeps BREAKING. A constructor or
destructor is several symbols (``C1`` for an object, ``C2`` for a base), and a
client may bind any of them, so NEW has to list each one OLD did. CastXML names
none of them; the old export table does, where it settles which are meant.

The removal of a class template's member keeps BREAKING too while the template
stays with a layout not proven to be the old one (``extern template struct
A<int>;`` dropped and a field of ``A`` moved): the symbol then works on an
object the consumer laid out otherwise. So does the removal of an instance
whose deduced return type may be another.
"""

from __future__ import annotations

from collections.abc import Collection

from ..elf_symbol_filter import FUNCTION_SYMBOL_TYPES, exported_symbol_names
from ..model import AbiSnapshot, Function, source_name_table as keys
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.execution_cache import memoized_property
from ..model.name_decoration import itanium_structors
from ..model.special_member_identity import resolve_special_member_linker_names
from ..model.synthetic_key import is_synthetic_ctor_key, is_synthetic_dtor_key
from .aggregate_initialization import lost_aggregate_initialization
from .constructor_replacement import pair_constructor_replacements
from .deduced_returns import deduced_return_may_differ
from .edge_query import export_table_covered
from .header_overloads import lost_header_overloads
from .hidden_friend import finish_friend_changes
from .instantiation_replacement import pair_instantiation_replacements
from .parameter_replacement import EXPORT_KEPT_RULE, pair_parameter_replacements
from .rebuilt_selection import added_list_constructors
from .reexported_names import drop_moved_inline_removals
from .short_names import drop_renamed_slots
from .template_instance_absence import member_owner
from .template_layouts import KeptLayouts

__all__ = ["finish_function_changes", "grade_declaration_removed_export_kept"]


class _LinkerNames:
    """The symbols a removed declaration of *old* is exported under."""

    def __init__(self, old: AbiSnapshot) -> None:
        self._old = old
        self._exports: Collection[str] | None = None
        if old.elf is not None and export_table_covered(old, "elf"):
            self._exports = exported_symbol_names(old.elf, FUNCTION_SYMBOL_TYPES)

    @memoized_property
    def _resolved(self) -> dict[str, tuple[str, ...]]:
        declarations = self._old.declarations
        found = resolve_special_member_linker_names(
            declarations.functions,
            self._exports or (),
            declarations.typedefs_qualified,
        )
        return {
            declarations.functions[index].mangled: (names.canonical, *names.variants)
            for index, names in found.items()
        }

    def of(self, symbol: str) -> tuple[str, ...]:
        """Every symbol of *symbol*'s declaration, or none when unknown."""
        if is_synthetic_ctor_key(symbol) or is_synthetic_dtor_key(symbol):
            return self._resolved.get(symbol, ())
        siblings = itanium_structors.sibling_spellings(symbol)
        if not siblings:
            return (symbol,)
        if self._exports is None:
            return ()
        return (symbol, *(s for s in siblings if s in self._exports))


class _UnprovenInstances:
    """The removed template instances whose surviving export may not be what an
    old client calls: the class template of a member stays in the headers with
    no proof that its instances keep their layout, or the return type is deduced
    from a body that changed."""

    def __init__(self, old: AbiSnapshot, new: AbiSnapshot) -> None:
        tables = (old.cxx_source_names, new.cxx_source_names)
        self._tables = tables
        self._returns = {f.mangled: f for f in old.declarations.functions}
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
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """*changes* with each ``func_removed`` whose symbol NEW still exports
    graded ``API_BREAK`` (disclosed via ``modulation_reason``, ADR-025 D4.1).

    Mutates the matching changes in place and returns the same list.
    """
    if new.elf is None or not export_table_covered(new, "elf"):
        return changes
    new_exports = exported_symbol_names(new.elf, FUNCTION_SYMBOL_TYPES)
    linker_names = _LinkerNames(old)
    unproven = _UnprovenInstances(old, new)
    for change in changes:
        if (
            change.kind is ChangeKind.FUNC_REMOVED
            and change.effective_verdict is None
            and (names := linker_names.of(change.symbol))
            and new_exports.issuperset(names)
            and not any(map(unproven.may_differ, names))
        ):
            change.effective_verdict = Verdict.API_BREAK
            change.modulation_reason = "declaration_removed_export_kept"
            change.modulation_rule = EXPORT_KEPT_RULE
    return changes


def finish_function_changes(
    changes: list[Change],
    old: AbiSnapshot,
    new: AbiSnapshot,
    functions: list[Function],
) -> list[Change]:
    """The functions detector's closing pass: grade removals whose export
    survives, then pair the others with what provably replaced them."""
    changes = finish_friend_changes(
        drop_renamed_slots(drop_moved_inline_removals(changes, old, new), old, new),
        old,
        new,
    )
    changes.extend(lost_header_overloads(old, new, changes, functions))
    changes.extend(lost_aggregate_initialization(old, new))
    changes.extend(added_list_constructors(old, new))
    # Grade first: a function whose export survives was not replaced, and each
    # pairing skips it. Built clients still call it.
    graded = grade_declaration_removed_export_kept(changes, old, new)
    return pair_instantiation_replacements(
        pair_constructor_replacements(
            pair_parameter_replacements(graded, old, new), old, new
        ),
        [f.mangled for f in old.declarations.functions],
        [f.mangled for f in new.declarations.functions],
    )
