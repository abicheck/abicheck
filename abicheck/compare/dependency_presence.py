# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors

"""Which one-sided types and aliases belong to a dependency, not the library.

A header snapshot keeps a system header's record, enum or typedef only while the
library's own declarations use it, so its maps are a usage inventory for
those names. When the last use goes, ``<stdint.h>`` still declares
``uint16_t`` and ``<vector>`` still declares ``std::vector``: the name was
not removed, and it was never this library's to remove. The slot that
stopped using it carries its own finding (a parameter, field, base or return
type change), so presence of such a name is not compared in either direction.
A definition both sides hold is still compared: a changed target or layout
reaches the library's slots.

Ownership comes from the recorded header origin. A name whose origin is
unknown (a debug-info snapshot, a header found only under a ``-I`` root, an older
baseline) keeps its presence finding, with two exceptions: debug info says which
aliases only headers of the compiler or the C library declare, and a record of
the standard library's own namespaces says who owns it by name. A recorded origin wins over
the name: ``std::hash<K>`` in the library's header is the library's own.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from ..model.execution_cache import memoized_property
from ..model.resolved_type import TOOLCHAIN_ALIAS_SLOT, slot_key
from ..model.stdlib_surface import stdlib_namespaces_excluded
from ..model.vocabulary import ScopeOrigin
from ..name_classification import STDLIB_TYPE_NAMESPACE_PREFIXES

if TYPE_CHECKING:
    from ..model import AbiSnapshot
    from ..model.entities import EnumType, RecordType

__all__ = ["DependencyPresence"]

_TOOLCHAIN_ALIAS = slot_key(TOOLCHAIN_ALIAS_SLOT, "")


def _alias_origins(side: AbiSnapshot) -> Mapping[str, ScopeOrigin]:
    if side.from_headers or not side.resolved_slot_types:
        return side.typedef_origins or {}
    return {
        key[len(_TOOLCHAIN_ALIAS) :]: ScopeOrigin.SYSTEM_HEADER
        for key in side.resolved_slot_types
        if key.startswith(_TOOLCHAIN_ALIAS)
    }


class DependencyPresence:
    """Whether a name only one side holds is a dependency's."""

    def __init__(self, old: AbiSnapshot, new: AbiSnapshot) -> None:
        self._pair = (old, new)
        self._origins = [_alias_origins(s) for s in (old, new)]

    @memoized_property
    def _exclude_stdlib(self) -> bool:
        """A library compared for its own ``std::`` surface owns those names."""
        return stdlib_namespaces_excluded(*self._pair)

    def owns(self, declaration: RecordType | EnumType) -> bool:
        """Whether *declaration* is a dependency's, by origin or namespace."""
        if declaration.origin is not ScopeOrigin.UNKNOWN:
            return declaration.origin is ScopeOrigin.SYSTEM_HEADER
        identity = declaration.qualified_name or declaration.name
        return (
            identity.startswith(STDLIB_TYPE_NAMESPACE_PREFIXES) and self._exclude_stdlib
        )

    def owns_alias(self, alias: str) -> bool:
        """Whether typedef *alias* is a dependency's, by origin or namespace."""
        return alias in self.typedef_aliases or (
            alias.startswith(STDLIB_TYPE_NAMESPACE_PREFIXES)
            and not any(alias in origins for origins in self._origins)
            and self._exclude_stdlib
        )

    @memoized_property
    def typedef_aliases(self) -> frozenset[str]:
        """Aliases every recorded declaration of which is in a system header.

        ``typedef_origins`` already merges a key's headers: an alias the
        library declares as well is public there, and one unattributed
        declaration leaves the key out.
        """
        system = ScopeOrigin.SYSTEM_HEADER
        return frozenset(
            alias
            for alias in self._origins[0].keys() | self._origins[1].keys()
            if all(origins.get(alias, system) is system for origins in self._origins)
        )
