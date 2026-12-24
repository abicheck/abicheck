# SPDX-License-Identifier: Apache-2.0
"""Records a headerless library makes public by exporting their typeinfo.

A type crosses the library boundary in a ``throw`` without appearing in any
signature: the client's ``catch`` names it and reads its layout. The compiler
exports ``_ZTI<type>`` exactly so the two sides agree on that type. With
headers, declarations decide what is public; without them the export table is
the only statement there is.
"""

from __future__ import annotations

from ..compare.export_names import default_export_names
from ..compare.internal_namespaces import TEMPLATE_ARG_RE
from ..model import AbiSnapshot
from ..model.owner_recovery import itanium_special_name_owner_scope_components
from ..name_classification import is_rtti_symbol

__all__ = ["exported_typeinfo_records"]


def exported_typeinfo_records(snap: AbiSnapshot) -> set[str]:
    """Qualified names of *snap*'s records whose typeinfo it exports."""
    if snap.from_headers or snap.elf_only_mode:
        return set()
    owners = set()
    for symbol in default_export_names(snap) or ():
        if is_rtti_symbol(symbol):
            scope = itanium_special_name_owner_scope_components(symbol)
            if scope is not None:
                owners.add("::".join(scope[0]))
    if not owners:
        return set()
    return {
        name
        for record in snap.declarations.types
        if _without_arguments(name := record.qualified_name or record.name) in owners
    }


def _without_arguments(name: str) -> str:
    """*name* with every template argument list removed."""
    before = None
    while before != name:
        before, name = name, TEMPLATE_ARG_RE.sub("", name)
    return name.strip()
