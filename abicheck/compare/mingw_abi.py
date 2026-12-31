# SPDX-License-Identifier: Apache-2.0
"""When Itanium C++ rules can be applied to a PE image."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.export_read import ExportReadState
from ..model.mangled_name import itanium_scope_components
from ..model.mangling_scheme import is_msvc_decorated
from ..model.owner_recovery import itanium_class_metadata_owner
from .record_lookup import RecordLookup

if TYPE_CHECKING:
    from ..model import AbiSnapshot


def mingw_cxx(side: AbiSnapshot) -> bool:
    """Require agreement between the header target and a local C++ entry.

    A C-only DLL, an incomplete export directory or a mixed MSVC/MinGW
    library does not establish which ABI describes the records in the header.
    """
    pe = side.pe
    if (
        pe is None
        or pe.machine != "IMAGE_FILE_MACHINE_AMD64"
        or pe.export_read is not ExportReadState.COMPLETE
        or not side.from_headers
    ):
        return False
    triple = (side.ast_toolchain or {}).get("target_triple_effective", "").lower()
    if not triple.startswith("x86_64-") or not triple.endswith(
        ("-mingw32", "-windows-gnu")
    ):
        return False
    if any(not e.name or is_msvc_decorated(e.name) or e.forwarder for e in pe.exports):
        return False
    return any(
        f.mangled in pe.export_map and itanium_scope_components(f.mangled) is not None
        for f in side.declarations.functions
    )


def itanium_pair(old: AbiSnapshot, new: AbiSnapshot) -> bool:
    """A PE side requires the same positive ABI evidence on both sides."""
    if any(s.pe is not None or s.platform == "pe" for s in (old, new)):
        return mingw_cxx(old) and mingw_cxx(new)
    return True


def narrowed_rtti(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """Itanium 2.9.5 records public base edges in exported RTTI.

    For a single non-virtual public base at offset zero the descriptor is
    __si_class_type_info. Making it nonpublic requires __vmi_class_type_info
    with the public flag clear. Require the same class's RTTI and vtable on
    both sides. A narrowing from protected to private has no such effect.
    """
    if old.pe is None or new.pe is None:
        return []
    narrowed = [
        c
        for c in changes
        if c.kind == ChangeKind.BASE_CLASS_ACCESS_NARROWED and c.old_value == "public"
    ]
    if not narrowed or not itanium_pair(old, new):
        return []
    common = old.pe.export_map.keys() & new.pe.export_map.keys()
    vtables = {name[4:] for name in common if name.startswith("_ZTV")}
    owners = {
        itanium_class_metadata_owner(name): name
        for name in common
        if name.startswith("_ZTI") and name[4:] in vtables
    }
    records = RecordLookup(old.declarations.types)
    current = RecordLookup(new.declarations.types)
    out = []
    for change in narrowed:
        before = records.resolve(change.symbol, change.entity_id)
        after = current.resolve(change.symbol, change.entity_id)
        if before is None or after is None:
            continue
        owner = before.qualified_name or before.name
        if (after.qualified_name or after.name) != owner:
            continue
        # Several public edges can be lost in one descriptor.
        if symbol := owners.pop(owner, None):
            out.append(
                make_change(
                    ChangeKind.RTTI_INHERITANCE_CHANGED,
                    symbol=symbol,
                    name=owner,
                    old="public",
                    new="nonpublic",
                    description=(
                        f"Exported RTTI for {owner} now marks a public direct base "
                        "nonpublic. Existing cross-casts and base exception handlers "
                        "can stop matching."
                    ),
                )
            )
    return out
