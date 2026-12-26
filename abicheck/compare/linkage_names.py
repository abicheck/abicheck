# SPDX-License-Identifier: Apache-2.0
"""What a changed ``asm("...")`` label does to the callers of a declaration.

A C declaration names one symbol, normally its own name. A label binds it to
another one (glibc's ``__REDIRECT``, 64-bit file offsets). The symbol differ
joins two C declarations by name when their symbols differ, so that their
signatures are compared. That join says nothing about the symbols themselves:

* the old symbol can be gone, so a built caller no longer starts;
* the new symbol can be new, which is an addition;
* a retained symbol can now belong to another declaration, so a built caller
  runs a function it did not ask for;
* a retained symbol can lose the name its callers write.

A symbol table decides what is gone or new only when it was read.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

from ..detector_registry import registry
from ..diff_helpers import make_change
from ..model import AbiSnapshot, Function, Variable
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.owner_recovery import is_mangled_identity
from ..model.surface_facts import (
    is_abi_visible,
    is_export_table_only_record,
    is_header_declared,
    surface_fact_summary,
)
from .export_names import default_export_names
from .public_surface import public_functions, public_variables

_Names = dict[str, set[str]]


def _exports(snapshot: AbiSnapshot) -> tuple[set[str], set[str]] | None:
    """The names a new link binds, and those a built caller can still find."""
    default = default_export_names(snapshot)
    if default is None:
        return None
    aliases = snapshot.elf.symbol_aliases if snapshot.elf is not None else {}
    return default, default | set(aliases)


def _unmangled(decl: Function | Variable) -> bool:
    """A declaration whose symbol does not spell its name and type."""
    return (
        bool(decl.name)
        and not is_mangled_identity(decl.mangled)
        and "::" not in decl.mangled
        and not is_export_table_only_record(decl)
        and is_abi_visible(decl)
    )


def _by_symbol(decls: Iterable[Function | Variable]) -> _Names:
    names: _Names = {}
    for decl in decls:
        names.setdefault(decl.mangled, set()).add(decl.name.rpartition("::")[2])
    return names


def _evidence(decl: Function | Variable) -> dict[str, Any]:
    return {
        "entity_id": decl.entity_id,
        "surface_facts": surface_fact_summary(decl),
        "symbol_binding": decl.elf_binding.value if decl.elf_binding else None,
    }


def _rebound_functions(
    old: Mapping[str, Function],
    new: Mapping[str, Function],
    old_exports: tuple[set[str], set[str]],
    new_exports: tuple[set[str], set[str]],
) -> list[Change]:
    """Findings for each C function whose symbol is another one now."""
    counts = [Counter(f.name for f in side.values()) for side in (old, new)]
    by_name = {f.name: f for f in new.values()}
    changes = []
    for symbol, before in old.items():
        after = by_name.get(before.name)
        if (
            after is None
            or symbol in new
            or after.mangled in old
            or any(count[before.name] != 1 for count in counts)
            # A change of language linkage is the function differ's finding.
            or not (before.is_extern_c and after.is_extern_c)
            or not (_unmangled(before) and _unmangled(after))
        ):
            continue
        if symbol in old_exports[0] and symbol not in new_exports[1]:
            changes.append(
                make_change(
                    ChangeKind.FUNC_REMOVED,
                    symbol=symbol,
                    name=before.name,
                    description=(
                        f"Exported symbol removed: {symbol}. The declaration of "
                        f"{before.name} now binds to {after.mangled}."
                    ),
                    old_value=symbol,
                    new_value=after.mangled,
                    **_evidence(before),
                )
            )
        if after.mangled in new_exports[0] and after.mangled not in old_exports[1]:
            changes.append(
                make_change(
                    ChangeKind.FUNC_ADDED,
                    symbol=after.mangled,
                    new=after.name,
                    **_evidence(after),
                )
            )
    return changes


def _renamed_owners(
    old: Mapping[str, Any],
    new: Mapping[str, Any],
    still_exported: set[str],
    removed: ChangeKind,
) -> list[Change]:
    """Findings for each retained symbol that other declarations name now."""
    left = {s: d for s, d in old.items() if _unmangled(d)}
    right = {s: d for s, d in new.items() if _unmangled(d)}
    before, after = _by_symbol(left.values()), _by_symbol(right.values())
    symbols_of: _Names = {}
    for symbol, names in before.items():
        for name in names:
            symbols_of.setdefault(name, set()).add(symbol)
    still_declared = {name for names in after.values() for name in names}
    changes = []
    for symbol in sorted(before.keys() & after.keys() & still_exported):
        if before[symbol] & after[symbol]:
            continue
        decl, was = left[symbol], ", ".join(sorted(before[symbol]))
        # The old headers bound the same name elsewhere, so it is another entity.
        others = sorted(name for name in after[symbol] if name in symbols_of)
        if others:
            changes.append(
                make_change(
                    ChangeKind.SYMBOL_REBOUND,
                    symbol=symbol,
                    name=symbol,
                    old=was,
                    new=", ".join(others),
                    old_value=was,
                    new_value=", ".join(others),
                    entity_id=decl.entity_id,
                )
            )
        elif (
            not before[symbol] & still_declared
            and is_header_declared(decl)
            and is_header_declared(right[symbol])
        ):
            now = ", ".join(sorted(after[symbol]))
            changes.append(
                make_change(
                    removed,
                    symbol=symbol,
                    name=was,
                    description=(
                        f"Declaration removed: {was}. Its symbol {symbol} is still "
                        f"exported and is declared as {now} now."
                    ),
                    old_value=was,
                    new_value=now,
                    effective_verdict=Verdict.API_BREAK,
                    modulation_reason="declaration_removed_export_kept",
                    modulation_rule="func_removed.export_kept",
                    **_evidence(decl),
                )
            )
    return changes


@registry.detector("linkage_names")
def diff_linkage_names(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Compare which symbol each unmangled declaration names."""
    old_exports, new_exports = _exports(old), _exports(new)
    if old_exports is None or new_exports is None:
        return []
    functions = public_functions(old), public_functions(new)
    variables = public_variables(old), public_variables(new)
    kept = old_exports[1] & new_exports[1]
    return [
        *_rebound_functions(*functions, old_exports, new_exports),
        *_renamed_owners(*functions, kept, ChangeKind.FUNC_REMOVED),
        *_renamed_owners(*variables, kept, ChangeKind.VAR_REMOVED),
    ]
