# SPDX-License-Identifier: Apache-2.0
"""Types a named module's interface declares without exporting them."""

from __future__ import annotations

from ..model import AbiSnapshot, ScopeOrigin
from ..model.source_name_table import module_private_names

__all__ = ["mark_module_private_types", "nameable_type_origins"]


def mark_module_private_types(snapshot: AbiSnapshot) -> None:
    """Give an unexported type the origin of one from a private header.

    An importer cannot name it, so its layout counts only where an exported
    declaration reaches it.
    """
    unexported = module_private_names(snapshot.cxx_source_names)
    if not unexported:
        return
    for record in snapshot.declarations.types:
        if (record.qualified_name or record.name) in unexported:
            record.origin = ScopeOrigin.PRIVATE_HEADER
    for enum in snapshot.declarations.enums:
        if (enum.qualified_name or enum.name) in unexported:
            enum.origin = ScopeOrigin.PRIVATE_HEADER


def nameable_type_origins(snapshot: AbiSnapshot) -> list[tuple[str, ScopeOrigin]]:
    """``(name, origin)`` of every record and enum but a module's own
    unexported ones: those come with the interface, so none of them leaks."""
    unexported = module_private_names(snapshot.cxx_source_names)
    decls = snapshot.declarations
    return [
        (r.name, r.origin)
        for r in decls.types
        if (r.qualified_name or r.name) not in unexported
    ] + [
        (e.name, e.origin)
        for e in decls.enums
        if (e.qualified_name or e.name) not in unexported
    ]
