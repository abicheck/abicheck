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
from ..model.surface_facts import is_binary_exported, is_header_declared
from .edge_query import export_table_covered
from .elf_alias_pairs import pair_elf_aliases
from .platform_export_delta import darwin_arm64_export

__all__ = ["grade_export_kept", "grade_variable_removed_export_kept"]


def grade_export_kept(change: Change, rule: str) -> None:
    change.effective_verdict = Verdict.API_BREAK
    change.modulation_reason = "declaration_removed_export_kept"
    change.modulation_rule = rule


def _direct_data(side: AbiSnapshot, symbol: str) -> bool:
    if side.pe is None:
        return darwin_arm64_export(side, symbol, data=True)
    entry = side.pe.export_map.get(symbol)
    return bool(
        side.pe.machine == "IMAGE_FILE_MACHINE_AMD64"
        and export_table_covered(side, "pe")
        and entry
        and entry.sym_type == PeSymbolType.DATA
        and not entry.forwarder
    )


def darwin_declared_data(old: AbiSnapshot, new: AbiSnapshot, symbol: str) -> bool:
    """A retained C data export in two stripped images, without a size claim."""
    for side in (old, new):
        debug = side.declarations.debug_layout
        if (
            side.language_profile != "c"
            or not darwin_arm64_export(side, symbol, data=True)
            or (debug and (debug.has_dwarf or debug.variable_signatures))
        ):
            return False
    before = old.variable_map.get(symbol)
    return bool(before and is_header_declared(before) and is_binary_exported(before))


def same_defined_data(
    old: AbiSnapshot, new: AbiSnapshot, symbol: str, *, array: str | None = None
) -> bool:
    """PE and Mach-O names carry no object size. Compare the two C definitions.

    Only direct data exports with independently recorded DWARF types
    qualify. Do not infer storage from a declaration or a forwarder.
    """
    if (old.pe is None) != (new.pe is None):
        return False
    signatures = []
    widths = []
    for side in (old, new):
        layout = side.declarations.debug_layout
        if (
            not _direct_data(side, symbol)
            or side.language_profile != "c"
            or not side.from_headers
            or not layout
            or not layout.variable_signatures
        ):
            return False
        var = layout.variable_signatures.get(symbol)
        if not var or var.name != symbol:
            return False
        signatures.append(var)
        widths.append(layout.base_types.get(var.type_name.partition("[")[0]))
    left, right = signatures
    if left.type_name != right.type_name or left.is_const != right.is_const:
        return False
    # An explicit alignment contract survives independently of scalar size.
    if old.macho and left.alignment_bits_fact != right.alignment_bits_fact:
        return False
    if array is not None:
        # Only an explicit definition of this exact fixed-width array
        # on both sides can establish the missing outer bound.
        # A 64-bit object cannot have more than twenty decimal digits of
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
    """Grade the loss of a declaration separately from loss of its object.

    ELF copy relocations require the same symbol type and size at each old
    version. A stripped Darwin image can establish a surviving direct export,
    but cannot establish the definition size. Disclose that limit explicitly.
    """
    removed = [
        change
        for change in changes
        if change.kind is ChangeKind.VAR_REMOVED and change.effective_verdict is None
    ]
    if removed and ((old.pe and new.pe) or (old.macho and new.macho)):
        for change in removed:
            if same_defined_data(old, new, change.symbol):
                grade_export_kept(change, "var_removed.export_kept")
            elif (
                darwin_declared_data(old, new, change.symbol)
                and change.symbol not in new.variable_map
            ):
                grade_export_kept(change, "var_removed.export_kept")
                change.modulation_reason = (
                    "The C declaration was removed but both Mach-O images export the object. "
                    "Old accesses break if the new definition is too small or underaligned. "
                    "Its size and alignment are unverified without debug information."
                )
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
