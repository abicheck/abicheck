# SPDX-License-Identifier: Apache-2.0
"""The class of a constructor or destructor, named as its record is.

CastXML mangles no implicit special member, and states no inline namespace in
the scope of one: ``~n::T`` stands for the destructor of ``n::v1::T``. An
exported one has its linker name, which says ``v1``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from ..model import source_name_table as keys

if TYPE_CHECKING:
    from ..model import AbiSnapshot

__all__ = ["owner_names"]


def owner_names(side: AbiSnapshot) -> Callable[[str | None], str | None]:
    """Turns the class a special member's key names into the name of its record.
    A name that two records could answer to stays as it is."""
    inline = keys.family_rows(side.cxx_source_names or {}, keys.INLINE_NAMESPACE)
    if not inline:
        return lambda owner: owner
    spell = keys.without_inline_namespaces(inline)
    records = {r.qualified_name or r.name for r in side.declarations.types}
    found: dict[str, str | None] = {}
    for name in records:
        short = spell(name)
        if short not in records:
            found[short] = None if short in found else name
    return lambda owner: (found.get(owner) or owner) if owner else owner
