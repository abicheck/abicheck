# SPDX-License-Identifier: Apache-2.0
"""Direct base displacements observable through an exported pointer result."""

from __future__ import annotations

from ..model import AbiSnapshot, RecordType
from ..model.call_interface import SYSV_AMD64
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from .base_class_diff import diff_bases
from .call_axis_shadow import abi_of
from .export_names import default_export_names


def _result(snap: AbiSnapshot, symbol: str) -> str | None:
    fn = snap.function_map.get(symbol)
    if fn is None or fn.return_pointer_depth != 1:
        return None
    fact = fn.return_type_identities_fact
    if fact is None or not fact.is_present or not fact.value or len(fact.value) != 1:
        return None
    name = fact.value[0]
    if name.isidentifier() and fn.return_type.replace(" ", "") == name + "*":
        return name
    return None


def _bases(record: RecordType, name: str) -> set[str]:
    if (
        record.is_opaque
        or record.is_union
        or (record.qualified_name or record.name) != name
        or record.bases_fact is None
        or not record.bases_fact.is_present
        or record.virtual_bases_fact is None
        or not record.virtual_bases_fact.is_present
        or record.resolved_virtual_bases()
    ):
        return set()
    direct = record.resolved_bases()
    offsets = record.base_offsets
    if len(set(direct)) != len(direct) or set(direct) != offsets.keys():
        return set()
    return set(direct) if all(off >= 0 for off in offsets.values()) else set()


def mixed_base_changes(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Require a common exported result and complete, static base coordinates.

    Neither missing edges nor a declaration order alone establish movement.
    The paired debug comparison owns records with DWARF on both sides.
    """
    from ..diff_layout import _check_base_offsets

    if any(
        s.language_profile not in ("cpp", None) or abi_of(s) != SYSV_AMD64
        for s in (old, new)
    ):
        return []
    header, binary = (old, new) if old.from_headers else (new, old)
    debug = binary.declarations.debug_layout
    own = header.declarations.debug_layout
    if debug is None or not debug.has_dwarf:
        return []
    uses: dict[str, list[str]] = {}
    for symbol in sorted(
        (default_export_names(old) or set()) & (default_export_names(new) or set())
    ):
        name = _result(old, symbol)
        if name and name == _result(new, symbol):
            uses.setdefault(name, []).append(symbol)
    changes = []
    for name, symbols in uses.items():
        if name not in debug.structs or name in debug.struct_odr_conflicts:
            continue
        if own and (name in own.structs or name in own.struct_odr_conflicts):
            continue
        a, b = old.type_by_name(name), new.type_by_name(name)
        if a is None or b is None:
            continue
        bases = _bases(a, name)
        if not bases or bases != _bases(b, name) or a.base_offsets == b.base_offsets:
            continue
        moved = _check_base_offsets(name, a, b)
        moved.extend(
            c
            for c in diff_bases(name, a, b)
            if c.kind == ChangeKind.BASE_CLASS_POSITION_CHANGED
        )
        for change in moved:
            change.affected_symbols = symbols.copy()
        changes.extend(moved)
    return changes
