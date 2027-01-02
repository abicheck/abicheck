# SPDX-License-Identifier: Apache-2.0
"""Bit-field observations shared by a C header and an opposite debug record."""

from __future__ import annotations

from ..demangle import _is_itanium_mangled
from ..model import AbiSnapshot, ParamKind, RecordType
from ..model.call_interface import SYSV_AMD64
from ..model.change import Change
from ..model.declarations import Param
from ..model.entities import TypeField
from .call_axis_shadow import abi_of
from .export_names import default_export_names


def _identity(param: Param) -> str | None:
    fact = param.type_identities_fact
    if (
        param.kind is not ParamKind.VALUE
        or param.pointer_depth
        or fact is None
        or not fact.is_present
        or not fact.value
        or len(fact.value) != 1
        or fact.value[0] != param.type
    ):
        return None
    return param.type


def _uses(old: AbiSnapshot, new: AbiSnapshot) -> dict[str, set[str]]:
    uses: dict[str, set[str]] = {}
    for symbol in (default_export_names(old) or set()) & (
        default_export_names(new) or set()
    ):
        if _is_itanium_mangled(symbol):
            continue
        a, b = old.function_map.get(symbol), new.function_map.get(symbol)
        if a is None or b is None or len(a.params) != len(b.params):
            continue
        for x, y in zip(a.params, b.params, strict=True):
            name = _identity(x)
            if name and name.isidentifier() and name == _identity(y):
                uses.setdefault(name, set()).add(symbol)
    return uses


def _fields(t: RecordType) -> dict[str, TypeField]:
    if t.kind != "struct" or t.is_opaque or t.is_union:
        return {}
    fields = {f.name: f for f in t.fields if f.name}
    return fields if len(fields) == sum(bool(f.name) for f in t.fields) else {}


def _known(f: TypeField) -> bool:
    if f.offset_bits is None or f.offset_bits < 0:
        return False
    if f.is_bitfield:
        return f.bitfield_bits is not None and f.bitfield_bits > 0
    return f.bitfield_bits is None


def mixed_bit_field_changes(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Compare positive layout facts only. Missing declarations prove no removal."""
    from ..diff_types import _diff_type_field_pair

    if any(
        s.language_profile not in ("c", None) or abi_of(s) != SYSV_AMD64
        for s in (old, new)
    ):
        return []
    header, binary = (old, new) if old.from_headers else (new, old)
    debug = binary.declarations.debug_layout
    if debug is None or not debug.has_dwarf:
        return []
    changes = []
    for name, exports in sorted(_uses(old, new).items()):
        if name not in debug.structs or name in debug.struct_odr_conflicts:
            continue
        own = header.declarations.debug_layout
        if own and name in own.structs:
            # The normal paired debug comparison owns these fields.
            continue
        a, b = old.type_by_name(name), new.type_by_name(name)
        if (
            a is None
            or b is None
            or (a.qualified_name or a.name) != name
            or (b.qualified_name or b.name) != name
        ):
            continue
        left, right = _fields(a), _fields(b)
        affected = sorted(exports)
        for field in sorted(left.keys() & right.keys()):
            x, y = left[field], right[field]
            if not (x.is_bitfield or y.is_bitfield) or not (_known(x) and _known(y)):
                continue
            for change in _diff_type_field_pair(
                name,
                field,
                x,
                y,
                check_type=False,
                entity_id=a.entity_id or b.entity_id,
            ):
                change.affected_symbols = affected.copy()
                changes.append(change)
    return changes
