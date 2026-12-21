# SPDX-License-Identifier: Apache-2.0
"""Corroborate an unverified header layout with two observed ELF loads.

A machine instruction has no source member identity. Report a risk only
when one displacement is the declared field offset and the other falls
in its padding under an independently reconstructed packing alternative.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

from ..diff_helpers import make_change
from ..model.abi_fundamental import AbiFundamental, FundamentalEncoding, Indirection
from ..model.cc_attributes import is_cc_attribute
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Function
from ..model.elf_facts import BENIGN_OSABI, ElfVersionBinding, SymbolBinding, SymbolType
from ..model.entities import RecordType
from ..model.export_read import ExportReadState
from ..model.member_kind import MemberKind
from ..model.snapshot import AbiSnapshot
from ..model.vocabulary import AccessLevel, ParamKind, ScopeOrigin, Visibility


@dataclass(frozen=True)
class _Member:
    name: str
    spelling: str
    abi: AbiFundamental
    offset: int
    alternatives: frozenset[int]


def _aligned(end: int, alignment: int) -> int:
    return (end + alignment - 1) // alignment * alignment


def _layout(rec: RecordType) -> tuple[_Member, ...]:
    """Accept plain integral structs only if natural layout reproduces the header."""
    if (
        rec.kind != "struct"
        or rec.is_opaque
        or rec.origin != ScopeOrigin.PUBLIC_HEADER
        or rec.resolved_bases()
        or rec.resolved_virtual_bases()
        or rec.resolved_vtable()
        or rec.is_union
    ):
        return ()
    members = []
    alignment = 1
    end = 0
    packed_end = {1: 0, 2: 0}
    for field in rec.fields:
        fact = field.type_abi_fact
        abi = fact.value if fact is not None and fact.is_present else None
        if (
            not field.name
            or field.is_bitfield
            or field.access != AccessLevel.PUBLIC
            or abi is None
            or abi.indirection != Indirection.NONE
            or abi.lanes
            or abi.encoding
            not in (FundamentalEncoding.SIGNED, FundamentalEncoding.UNSIGNED)
            or abi.size not in (1, 2, 4, 8)
            or abi.align != abi.size
        ):
            return ()
        offset = _aligned(end, abi.align)
        if field.offset_bits != offset * 8:
            return ()
        candidates = set()
        for pack, previous in packed_end.items():
            pos = _aligned(previous, min(pack, abi.align))
            packed_end[pack] = pos + abi.size
            # A switch between two legal members is a body edit. Only the
            # unused bytes immediately before this member qualify.
            if end <= pos < offset:
                candidates.add(pos)
        members.append(
            _Member(field.name, field.type, abi, offset, frozenset(candidates))
        )
        end = offset + abi.size
        alignment = max(alignment, abi.align)
    if (
        rec.size_bits != 8 * _aligned(end, alignment)
        or rec.alignment_bits != alignment * 8
    ):
        return ()
    return tuple(members)


def _loads(snap: AbiSnapshot) -> dict[str, int]:
    elf = snap.elf
    if (
        elf is None
        or not elf.rdi_load32_offsets
        or elf.machine != "EM_X86_64"
        or elf.elf_class != 64
        or elf.ei_data != "LSB"
        or elf.osabi not in BENIGN_OSABI
        or elf.export_read != ExportReadState.COMPLETE
        or elf.is_pie
        or elf.has_textrel
    ):
        return {}
    # A stored offset alone cannot establish that its export is in scope.
    return {
        sym.name: elf.rdi_load32_offsets[sym.name]
        for sym in elf.symbols
        if sym.name in elf.rdi_load32_offsets
        and len(elf.symbol_aliases[sym.name]) == 1
        and sym.sym_type == SymbolType.FUNC
        and sym.binding == SymbolBinding.GLOBAL
        and sym.is_default
        and not sym.version
        and sym.version_binding == ElfVersionBinding.UNVERSIONED
    }


def _signature(fn: Function) -> tuple[str, AbiFundamental] | None:
    kind = fn.member_kind_fact
    ret = fn.return_type_abi_fact
    if (
        fn.origin != ScopeOrigin.PUBLIC_HEADER
        or fn.visibility != Visibility.PUBLIC
        or not fn.is_extern_c
        or fn.is_variadic
        or fn.return_pointer_depth
        or len(fn.params) != 1
        or kind is None
        or not kind.is_present
        or kind.value != MemberKind.FREE
        or ret is None
        or not ret.is_present
        or ret.value is None
        or ret.value.size != 4
        or any(
            is_cc_attribute(a) and a != "sysv_abi" for a in fn.contract_attributes or ()
        )
    ):
        return None
    param = fn.params[0]
    names = param.type_identities_fact
    if (
        param.kind != ParamKind.POINTER
        or param.pointer_depth != 1
        or names is None
        or not names.is_present
        or not names.value
        or len(names.value) != 1
    ):
        return None
    return names.value[0], ret.value


def _records(snap: AbiSnapshot) -> dict[str, RecordType]:
    result: dict[str, RecordType] = {}
    seen = set()
    for rec in snap.declarations.types:
        key = rec.qualified_name or rec.name
        if key in seen:
            result.pop(key, None)
        else:
            result[key] = rec
            seen.add(key)
    return result


def pointer_layout_risks(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Called only when both sides lack layout switches, debug and build evidence."""
    before, after = _loads(old), _loads(new)
    moved = {s for s in before.keys() & after.keys() if before[s] != after[s]}
    if not moved:
        return []
    for snap in (old, new):
        counts = Counter(
            f.mangled for f in snap.declarations.functions if f.mangled in moved
        )
        moved = {s for s in moved if counts[s] == 1}
    left, right = _records(old), _records(new)
    # Several accessors can share a large record. Check its offsets once.
    layouts: dict[str, dict[int, _Member]] = {}
    changes: dict[tuple[str, str, int, int], list[str]] = defaultdict(list)
    for symbol in sorted(moved):
        a, b = old.function_map.get(symbol), new.function_map.get(symbol)
        if not a or not b:
            continue
        signature = _signature(a)
        if not signature or signature != _signature(b):
            continue
        key, result = signature
        if key not in left or key not in right:
            continue
        if key not in layouts:
            layout = _layout(left[key])
            layouts[key] = (
                {m.offset: m for m in layout} if layout == _layout(right[key]) else {}
            )
        x, y = before[symbol], after[symbol]
        member = layouts[key].get(max(x, y))
        if member and member.abi == result and min(x, y) in member.alternatives:
            changes[key, member.name, x, y].append(symbol)
    return [
        make_change(
            ChangeKind.LAYOUT_BUILD_CONFIG_UNVERIFIED,
            symbol=right[key].name,
            qualified_name=key,
            field_name=name,
            entity_id=left[key].entity_id or right[key].entity_id,
            affected_symbols=symbols,
            old=str(x),
            new=str(y),
            description=(
                f"For {key}.{name}, the 32-bit load in {', '.join(symbols)} moved from {x} to {y} bytes "
                "from the start of the argument. One offset matches the public header and the other "
                "matches a packed layout. Check the provider build flags or debug layout before "
                "assuming compatibility."
            ),
        )
        for (key, name, x, y), symbols in changes.items()
    ]
