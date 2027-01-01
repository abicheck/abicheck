# SPDX-License-Identifier: Apache-2.0
"""When Itanium C++ rules can be applied to a PE image."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.cxx_artifact_symbols import cxx_class_artifact_kind
from ..model.export_read import ExportReadState
from ..model.macho_facts import MachoSymbolType
from ..model.mangled_name import itanium_scope_components
from ..model.mangling_scheme import is_msvc_decorated
from ..model.owner_recovery import itanium_class_metadata_owner
from .record_lookup import RecordLookup

if TYPE_CHECKING:
    from ..model import AbiSnapshot


def mingw_amd64_headers(side: AbiSnapshot) -> bool:
    """A complete AMD64 DLL export table and matching Windows GNU headers."""
    pe = side.pe
    target = (side.ast_toolchain or {}).get("target_triple_effective", "")
    parts = target.lower().split("-")
    return (
        pe is not None
        and pe.machine == "IMAGE_FILE_MACHINE_AMD64"
        and pe.export_read is ExportReadState.COMPLETE
        and side.from_headers
        and parts[0] == "x86_64"
        and (parts[-1] == "mingw32" or parts[-2:] == ["windows", "gnu"])
    )


def mingw_cxx(side: AbiSnapshot) -> bool:
    """Require agreement between the header target and a local C++ entry.

    A C-only DLL, an incomplete export directory or a mixed MSVC/MinGW
    library does not establish which ABI describes the records in the header.
    """
    pe = side.pe
    if pe is None or not mingw_amd64_headers(side):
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


def _shared_class_data(old: AbiSnapshot, new: AbiSnapshot) -> set[str]:
    if old.pe is not None and new.pe is not None:
        return old.pe.export_map.keys() & new.pe.export_map.keys()
    if (
        old.macho is None
        or new.macho is None
        or old.macho.cpu_type != new.macho.cpu_type
    ):
        return set()
    common = []
    for image in (old.macho, new.macho):
        if image.export_read is not ExportReadState.COMPLETE:
            return set()
        common.append(
            {
                e.name
                for e in image.exports
                if e.is_data and e.sym_type != MachoSymbolType.REEXPORT
            }
        )
    return common[0] & common[1]


def narrowed_rtti(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """Itanium 2.9.5 records public base edges in exported RTTI.

    For a single non-virtual public base at offset zero the descriptor is
    __si_class_type_info. Making it nonpublic requires __vmi_class_type_info
    with the public flag clear. Require the same class's RTTI and vtable on
    both sides. A narrowing from protected to private has no such effect.
    """
    narrowed = [
        c
        for c in changes
        if c.kind == ChangeKind.BASE_CLASS_ACCESS_NARROWED and c.old_value == "public"
    ]
    if not narrowed or not itanium_pair(old, new):
        return []
    common = _shared_class_data(old, new)
    if not common:
        return []
    # Match the encoded type exactly, before the owner lookup strips ABI tags.
    vtables = {name[4:] for name in common if cxx_class_artifact_kind(name) == "vtable"}
    owners = {
        itanium_class_metadata_owner(name): name
        for name in common
        if cxx_class_artifact_kind(name) == "typeinfo" and name[4:] in vtables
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
