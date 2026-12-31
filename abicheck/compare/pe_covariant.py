# SPDX-License-Identifier: Apache-2.0
"""Fixed result adjustments in MinGW primary vtables (Itanium §2.5.2).

CastXML's declared method sequence does not include the extra entry the
derived class gets when its result needs adjustment. Unlike ELF dynamic
symbols, PE exports do not give the byte size of the vtable. Corroborate
the changed override with a matching DLL thunk and the measured base offset.
"""

from __future__ import annotations

from ..diff_helpers import make_change
from ..model import AbiSnapshot
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.export_read import ExportReadState
from ..model.mangled_name import itanium_scope_components
from ..model.pe_facts import PeSymbolType
from .covariant_return import plain_class_pointer
from .itanium_thunk import parse_thunk


def _override(
    snap: AbiSnapshot, owner: str, method: str, suffix: str
) -> tuple[str, str] | None:
    """Direct primary-base method and its pointer result in this build."""
    derived = snap.type_by_name(owner)
    override = snap.function_map.get(method)
    if (
        derived is None
        or (derived.qualified_name or derived.name) != owner
        or method not in derived.resolved_vtable()
        or derived.virtual_bases_fact is None
        or not derived.virtual_bases_fact.is_present
        or override is None
        or not override.is_virtual
    ):
        return None
    for base in derived.resolved_bases():
        if (
            derived.base_offsets.get(base) != 0
            or base in derived.resolved_virtual_bases()
        ):
            continue
        parent = snap.type_by_name(base)
        symbol = f"_ZN{len(base)}{base}{suffix}"
        inherited = snap.function_map.get(symbol)
        if (
            parent is None
            or (parent.qualified_name or parent.name) != base
            or symbol not in parent.resolved_vtable()
            or inherited is None
            or not inherited.is_virtual
            or [p.type for p in inherited.params] != [p.type for p in override.params]
        ):
            continue
        if pointer := plain_class_pointer(inherited.return_type):
            return symbol, pointer
    return None


def _split_slot(
    old: AbiSnapshot, new: AbiSnapshot, method: str, signature: str
) -> tuple[str, int] | None:
    """Prove that one shared entry becomes a base thunk and a direct entry."""
    parts = itanium_scope_components(method)
    if not parts or len(parts) != 2:
        return None
    owner = parts[0]
    prefix = f"_ZN{len(owner)}{owner}"
    if not method.startswith(prefix):
        return None
    suffix = method[len(prefix) :]
    before = _override(old, owner, method, suffix)
    if not before or before != _override(new, owner, method, suffix):
        return None
    base = before[1]
    left = plain_class_pointer(old.function_map[method].return_type)
    right = plain_class_pointer(new.function_map[method].return_type)
    if left != base or not right or right == base:
        return None
    result = new.type_by_name(right)
    if (
        result is None
        or (result.qualified_name or result.name) != right
        or base not in result.resolved_bases()
        or result.virtual_bases_fact is None
        or not result.virtual_bases_fact.is_present
        or base in result.resolved_virtual_bases()
    ):
        return None
    bits = result.base_offsets.get(base)
    if bits is None or bits <= 0 or bits % 8:
        return None
    # Itanium §5.1.4.2: unchanged receiver, fixed positive result offset.
    offset = bits // 8
    return (owner, offset) if signature == f"c:h0_h{offset}" else None


def pe_covariant_slots(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Report a new entry only for a directly exported method and vtable."""
    if not old.declarations.types or not new.declarations.types:
        return []
    exports: list[dict[str, PeSymbolType]] = []
    for side in (old, new):
        pe = side.pe
        if (
            side.static_archive
            or pe is None
            or pe.machine != "IMAGE_FILE_MACHINE_AMD64"
            or pe.export_read != ExportReadState.COMPLETE
        ):
            return []
        exports.append(
            {
                e.name: PeSymbolType.FORWARDED if e.forwarder else e.sym_type
                for e in pe.exports
            }
        )
    previous, current = exports
    changes = []
    for thunk in sorted(current.keys() - previous.keys()):
        parsed = parse_thunk(thunk)
        if not parsed or current[thunk] != PeSymbolType.EXPORTED:
            continue
        method = "_Z" + parsed[0]
        split = _split_slot(old, new, method, parsed[1])
        if not split:
            continue
        owner, offset = split
        table = f"_ZTV{len(owner)}{owner}"
        if all(
            side.get(method) == PeSymbolType.EXPORTED
            and side.get(table) == PeSymbolType.DATA
            for side in exports
        ):
            changes.append(
                make_change(
                    ChangeKind.TYPE_VTABLE_CHANGED,
                    symbol=owner,
                    old=method,
                    new=f"{thunk}, {method}",
                    description=(
                        f"{table}: {method} now needs a separate virtual entry. "
                        f"The primary base slot uses {thunk} to adjust the result by "
                        f"+{offset} bytes."
                    ),
                )
            )
    return changes
