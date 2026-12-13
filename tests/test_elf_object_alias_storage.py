# SPDX-License-Identifier: Apache-2.0
"""A loader-visible alias contract concerns only symbols retained by both inputs."""

from __future__ import annotations

from abicheck.compare.elf_storage_aliases import exported_storage_alias_changes
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.elf_facts import ElfMetadata, ElfSymbol, SymbolBinding, SymbolType


def _elf(
    symbols: tuple[str, ...], groups: tuple[tuple[str, ...], ...] | None
) -> ElfMetadata:
    return ElfMetadata(
        symbols=[
            ElfSymbol(name, sym_type=SymbolType.OBJECT, size=4) for name in symbols
        ],
        object_alias_groups=groups,
    )


def test_rebinding_retained_data_alias_changes_storage_peers() -> None:
    symbols = ("alternate", "mirror", "primary")
    old = _elf(symbols, (("mirror", "primary"),))
    new = _elf(symbols, (("alternate", "mirror"),))

    changes = exported_storage_alias_changes(old, new)

    assert {change.symbol for change in changes} == set(symbols)
    assert {change.kind for change in changes} == {
        ChangeKind.EXPORTED_OBJECT_ALIAS_CHANGED
    }
    alias = next(change for change in changes if change.symbol == "mirror")
    assert (alias.old_value, alias.new_value) == (
        "mirror, primary",
        "alternate, mirror",
    )


def test_absent_alias_evidence_and_removed_symbols_do_not_invent_a_rebind() -> None:
    old = _elf(("mirror", "primary"), (("mirror", "primary"),))
    unknown = _elf(("mirror", "primary"), None)
    removed = _elf(("primary",), ())

    assert exported_storage_alias_changes(old, unknown) == []
    assert exported_storage_alias_changes(old, removed) == []


def test_weak_alias_change_requires_observation_on_both_sides() -> None:
    old = _elf(("mirror", "primary"), ())
    new = _elf(("mirror", "primary"), ())
    for snapshot in (old, new):
        snapshot.symbols[0].binding = SymbolBinding.WEAK
    new.weak_object_alias_groups = (("mirror", "primary"),)

    assert exported_storage_alias_changes(old, new) == []

    old.weak_object_alias_groups = ()
    assert {change.symbol for change in exported_storage_alias_changes(old, new)} == {
        "mirror",
        "primary",
    }
