# SPDX-License-Identifier: Apache-2.0
"""A variable's declaration left the headers while its export stayed.

The counterpart of ``declaration_removed_export_kept`` for data. It is a module
of its own because the detector registry grades variables from every detector,
and the function rule reads detector modules that import the registry.
"""

from __future__ import annotations

from ..elf_symbol_filter import VARIABLE_SYMBOL_TYPES, exported_symbol_names
from ..model import AbiSnapshot
from ..model.availability import FactStatus
from ..model.c_array_declarators import fixed_array
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.elf_facts import ElfMetadata
from ..model.pe_facts import PeSymbolType
from .edge_query import export_table_covered
from .elf_alias_pairs import pair_elf_aliases

__all__ = ["grade_export_kept", "grade_variable_removed_export_kept"]


def grade_export_kept(change: Change, rule: str) -> None:
    change.effective_verdict = Verdict.API_BREAK
    change.modulation_reason = "declaration_removed_export_kept"
    change.modulation_rule = rule


def same_pe_data(
    old: AbiSnapshot, new: AbiSnapshot, symbol: str, *, array: str | None = None
) -> bool:
    """PE names carry no object size. Compare the two C definitions.

    Only direct data exports with independently recorded DWARF types
    qualify. Do not infer storage from a declaration or a forwarder.
    """
    signatures = []
    widths = []
    for side in (old, new):
        layout = side.declarations.debug_layout
        if (
            side.pe is None
            or side.pe.machine != "IMAGE_FILE_MACHINE_AMD64"
            or side.language_profile != "c"
            or not side.from_headers
            or not export_table_covered(side, "pe")
            or not layout
            or not layout.variable_signatures
        ):
            return False
        entry = side.pe.export_map.get(symbol)
        var = layout.variable_signatures.get(symbol)
        if (
            not entry
            or entry.sym_type != PeSymbolType.DATA
            or entry.forwarder
            or not var
            or var.name != symbol
        ):
            return False
        signatures.append(var)
        widths.append(layout.base_types.get(var.type_name.partition("[")[0]))
    left, right = signatures
    if left.type_name != right.type_name or left.is_const != right.is_const:
        return False
    if array is not None:
        # Only an explicit definition of this exact fixed-width array
        # on both sides can establish the missing outer bound.
        # A PE64 object cannot have more than twenty decimal digits of
        # extent. Reject noncanonical spellings, including octal bounds.
        shape = fixed_array(array) if len(array.partition("[")[2]) <= 21 else None
        return (
            shape is not None
            and shape[1] > 0
            and array == left.type_name == f"{shape[0]}[{shape[1]}]"
            and bool(widths[0])
            and widths[0] == widths[1]
        )
    a, b = left.type_abi_fact, right.type_abi_fact
    return bool(
        a is not None
        and b is not None
        and a.status == b.status == FactStatus.PRESENT
        and a.value is not None
        and a.value == b.value
    )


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
    if removed and old.pe and new.pe:
        for change in removed:
            if same_pe_data(old, new, change.symbol):
                grade_export_kept(change, "var_removed.export_kept")
        return changes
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
