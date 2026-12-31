# SPDX-License-Identifier: Apache-2.0
"""Compare the address identity of retained ELF and Mach-O data exports."""

from __future__ import annotations

from collections import Counter

from ..diff_helpers import make_change
from ..elf_symbol_filter import is_abi_relevant_elf_symbol
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.elf_facts import ElfMetadata, SymbolBinding, SymbolType
from ..model.macho_facts import MachoMetadata, MachoSymbolType
from ..model.name_decoration.elf_version import ElfVersioned, encode


def _public_data_exports(
    elf: ElfMetadata,
    *,
    include_weak: bool,
    include_versioned: bool,
    symbol_type: SymbolType = SymbolType.OBJECT,
) -> set[str]:
    bindings = {SymbolBinding.GLOBAL}
    if include_weak:
        bindings.add(SymbolBinding.WEAK)
    if include_versioned:
        names = [
            encode(ElfVersioned(symbol.name, symbol.version or None))
            for symbol in elf.symbols
        ]
        counts = Counter(names)
        return {
            name
            for name, symbol in zip(names, elf.symbols)
            if counts[name] == 1
            and symbol.sym_type is symbol_type
            and symbol.binding in bindings
            and symbol.size > 0
            and is_abi_relevant_elf_symbol(symbol.name)
        }
    return {
        name
        for name, aliases in elf.symbol_aliases.items()
        if len(aliases) == 1
        and (symbol := aliases[0]).sym_type is SymbolType.OBJECT
        and symbol.binding in bindings
        and not symbol.version
        and symbol.size > 0
        and is_abi_relevant_elf_symbol(name)
    }


def _memberships(
    groups: tuple[tuple[str, ...], ...], retained: set[str]
) -> dict[str, tuple[str, ...]]:
    memberships = {}
    for group in groups:
        present = tuple(name for name in group if name in retained)
        if len(present) > 1:
            memberships.update(dict.fromkeys(present, present))
    return memberships


def _object_alias_changes(old: ElfMetadata, new: ElfMetadata) -> list[Change]:
    old_groups, new_groups = old.object_alias_groups, new.object_alias_groups
    if old_groups is None or new_groups is None:
        return []
    additional = (
        (old.weak_object_alias_groups, new.weak_object_alias_groups),
        (old.versioned_object_alias_groups, new.versioned_object_alias_groups),
    )
    include_weak, include_versioned = (
        left is not None and right is not None for left, right in additional
    )
    shared = [
        (left, right)
        for left, right in additional
        if left is not None and right is not None
    ]
    if old_groups == new_groups and all(left == right for left, right in shared):
        return []
    retained = _public_data_exports(
        old, include_weak=include_weak, include_versioned=include_versioned
    ) & _public_data_exports(
        new, include_weak=include_weak, include_versioned=include_versioned
    )
    previous = _memberships(old_groups, retained)
    current = _memberships(new_groups, retained)
    for left, right in shared:
        previous.update(_memberships(left, retained))
        current.update(_memberships(right, retained))
    return _changed_memberships(previous, current)


def _changed_memberships(
    previous: dict[str, tuple[str, ...]], current: dict[str, tuple[str, ...]]
) -> list[Change]:
    return [
        make_change(
            ChangeKind.EXPORTED_OBJECT_ALIAS_CHANGED,
            symbol=name,
            old=", ".join(previous.get(name, (name,))),
            new=", ".join(current.get(name, (name,))),
        )
        for name in sorted(previous.keys() | current.keys())
        if previous.get(name) != current.get(name)
    ]


def exported_storage_alias_changes(old: ElfMetadata, new: ElfMetadata) -> list[Change]:
    changes = _object_alias_changes(old, new)
    old_tls, new_tls = old.tls_alias_groups, new.tls_alias_groups
    if old_tls is None or new_tls is None or old_tls == new_tls:
        return changes
    retained = _public_data_exports(
        old, include_weak=True, include_versioned=True, symbol_type=SymbolType.TLS
    ) & _public_data_exports(
        new, include_weak=True, include_versioned=True, symbol_type=SymbolType.TLS
    )
    changes.extend(
        _changed_memberships(
            _memberships(old_tls, retained), _memberships(new_tls, retained)
        )
    )
    return changes


def macho_storage_alias_changes(old: MachoMetadata, new: MachoMetadata) -> list[Change]:
    """Compare only retained exports with addresses measured on both sides."""
    before, after = old.data_export_groups, new.data_export_groups
    if (
        before is None
        or after is None
        or before == after
        or not old.cpu_type
        or old.cpu_type != new.cpu_type
        or old.filetype != "MH_DYLIB"
        or new.filetype != "MH_DYLIB"
    ):
        return []
    retained = set(old.measured_data_exports.intersection(new.measured_data_exports))
    for side in (old, new):
        retained.intersection_update(
            e.name
            for e in side.exports
            if e.is_data and e.sym_type is MachoSymbolType.EXPORTED and not e.is_weak
        )
    return _changed_memberships(
        _memberships(before, retained), _memberships(after, retained)
    )
