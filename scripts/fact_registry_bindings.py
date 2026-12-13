# SPDX-License-Identifier: Apache-2.0
"""Model fields with registered extension facts shared by save and load."""

from __future__ import annotations


def registered_extension_bindings() -> set[tuple[str, str]]:
    from abicheck.storage.elf_object_alias_fact import ELF_STORAGE_ALIAS_FACTS
    from abicheck.storage.extension_facts import _HEADER_TABLES, EXTENSION_FACTS

    return {
        (owner, attr)
        for owner, bindings in (
            ("AbiSnapshot", _HEADER_TABLES),
            ("ElfMetadata", ELF_STORAGE_ALIAS_FACTS),
        )
        for attr, codec in bindings
        if codec in EXTENSION_FACTS
    }
