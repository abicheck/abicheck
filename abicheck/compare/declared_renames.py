# SPDX-License-Identifier: Apache-2.0
"""Corroborate public C prefix renames on ELF with two header inventories.

ADR-027 D4.2 requires unique type closures on *both* changed surfaces.
For a by-value scalar signature the closure is just its ordered slots.
The other gates are independent. A unique signature alone cannot establish
a rename, and byte-identical functions may be unrelated stubs.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence

from ..binary_fingerprint import _MIN_SYMBOL_SIZE
from ..diff_helpers import make_change
from ..diff_symbols_renames import _plausible_rename
from ..model import AbiSnapshot, Function
from ..model.abi_fundamental import AbiFundamental, Indirection
from ..model.availability import FactStatus
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.elf_facts import (
    ElfMetadata,
    ElfSymbol,
    ElfVersionBinding,
    SymbolBinding,
    SymbolType,
)
from ..model.header_exclusion_record import excluded_headers_from_toolchain
from ..model.header_parse_coverage import header_parse_excluded
from ..model.snapshot_reliability import both_header_aware
from ..model.surface_facts import (
    binary_exported,
    declared_in_headers,
    in_public_contract,
)
from .edge_query import export_table_covered

_Signature = tuple[AbiFundamental, ...]


def _signature(fn: Function) -> _Signature | None:
    """Decline indirect, vector and incomplete slots, even if spellings match."""
    slots = []
    for fact in (fn.return_type_abi_fact, *(p.type_abi_fact for p in fn.params)):
        if fact is None or fact.status is not FactStatus.PRESENT or fact.value is None:
            return None
        abi = fact.value
        if abi.indirection is not Indirection.NONE or abi.lanes:
            return None
        slots.append(abi)
    return tuple(slots)


def _public_c(fn: Function) -> bool:
    variadic = fn.is_variadic_fact
    attrs = fn.contract_attributes_fact
    return (
        fn.is_extern_c
        and fn.name == fn.mangled
        and all(
            fact.status is FactStatus.PRESENT and fact.value is True
            for fact in (
                declared_in_headers(fn),
                in_public_contract(fn),
                binary_exported(fn),
            )
        )
        and variadic is not None
        and variadic.status is FactStatus.PRESENT
        and variadic.value is False
        and attrs is not None
        and attrs.status is FactStatus.PRESENT
        and attrs.value == []
    )


def _eligible(
    changed: set[str],
    functions: Mapping[str, Function],
    elf: ElfMetadata,
    other: ElfMetadata,
) -> dict[str, ElfSymbol]:
    # Count before filtering. A second identical implementation (even a
    # retained alias) or a second changed declaration sharing the signature
    # makes the attribution unsafe, whatever their names.
    signatures = {name: _signature(functions[name]) for name in changed}
    counts = Counter(signatures.values())
    codes = Counter(s.code_hash for s in elf.symbols if s.code_hash)
    result = {}
    for name, sig in signatures.items():
        if sig is None or counts[sig] != 1 or name in other.symbol_aliases:
            continue
        aliases = elf.symbol_aliases.get(name, [])
        if len(aliases) != 1:
            continue
        sym = aliases[0]
        if (
            sym.sym_type is SymbolType.FUNC
            and sym.binding is SymbolBinding.GLOBAL
            and sym.visibility == "default"
            and sym.is_default
            and sym.version_binding is not ElfVersionBinding.UNKNOWN
            and sym.size >= _MIN_SYMBOL_SIZE
            and codes[sym.code_hash] == 1
            and _public_c(functions[name])
        ):
            result[name] = sym
    return result


def declared_prefix_renames(
    old: AbiSnapshot,
    new: AbiSnapshot,
    old_map: Mapping[str, Function],
    new_map: Mapping[str, Function],
    pairs: Sequence[tuple[str, str]],
) -> list[Change]:
    """Add evidence for structurally confirmed prefix pairs, with no fuzzy pass."""
    if not pairs:
        return []
    a, b = old.elf, new.elf
    if (
        a is None
        or b is None
        or not both_header_aware(old, new)
        or not a.machine
        or (a.machine, a.elf_class, a.ei_data, a.osabi, a.e_flags)
        != (b.machine, b.elf_class, b.ei_data, b.osabi, b.e_flags)
    ):
        return []
    if any(
        snap.elf_only_mode
        or not export_table_covered(snap, "elf")
        or header_parse_excluded(snap)
        or excluded_headers_from_toolchain(snap.ast_toolchain)
        for snap in (old, new)
    ):
        return []

    removed = _eligible(old_map.keys() - new_map.keys(), old_map, a, b)
    added = _eligible(new_map.keys() - old_map.keys(), new_map, b, a)
    changes = []
    for before, after in pairs:
        left, right = removed.get(before), added.get(after)
        if left is None or right is None:
            continue
        first, second = old_map[before], new_map[after]
        if (
            left.code_hash == right.code_hash
            and left.size == right.size
            and left.version == right.version
            and left.version_binding == right.version_binding
            and first.return_type == second.return_type
            and [p.type for p in first.params] == [p.type for p in second.params]
            and _signature(first) == _signature(second)
            and _plausible_rename(before, after)
        ):
            changes.append(
                make_change(
                    ChangeKind.FUNC_LIKELY_RENAMED,
                    symbol=before,
                    old=before,
                    new=after,
                    symbol_binding=left.binding.value,
                    description=(
                        f"Function likely renamed: {before} → {after} "
                        f"(matching public C signature and {left.size} identical code bytes)"
                    ),
                )
            )
    return changes
