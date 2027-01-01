# SPDX-License-Identifier: Apache-2.0
"""Attach ADR-094 D8 evidence to precisely the E13/E14 signature edits.

Without headers, debug info proves the edits of a result alone: ``void`` that
became a scalar in ``rax`` or ``xmm0``, and a word that became ``void *`` or the
reverse. For the first, the old caller reads no result and loses both
registers in any call of the default convention. Clang states another
convention (``preserve_most`` keeps ``rax``), which ends the proof. GCC omits
one that passes arguments elsewhere, so an edit that depends on the argument
registers stays unproven there.
"""

from __future__ import annotations

from collections import Counter

from ..model.call_interface import SYSV_AMD64, returns_scalar_register
from ..model.cc_attributes import GCC_C_CALL_ABI_PREFIX, header_default_callback_abi
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Function
from ..model.pe_facts import PeSymbolType
from ..model.snapshot import AbiSnapshot
from ..model.surface_facts import is_binary_exported, is_header_declared
from .call_axis_shadow import SIGNATURE_KINDS, abi_of, call_axis_shadow
from .call_interface import AxisStatus
from .mingw_abi import mingw_amd64_headers
from .platform_export_delta import darwin_arm64_export


def _linux_lp64(snapshot: AbiSnapshot) -> bool:
    target = snapshot.ast_toolchain or {}
    triple = target.get("target_triple_effective", "")
    return (
        snapshot.from_headers
        and isinstance(triple, str)
        and target.get("target_pointer_width") == "64"
        and target.get("target_endianness") == "little"
        and header_default_callback_abi(snapshot) == "sysv_abi"
    )


def swaps_word_and_pointer(left: str, right: str) -> bool:
    # A pointer to a different data type can change the pointee contract.
    # Equal register widths alone do not justify that edit.
    forms = {" ".join(text.replace("*", " *").split()) for text in (left, right)}
    return "void *" in forms and bool(
        forms & {"long", "long int", "signed long", "signed long int"}
    )


def _single_edit(before: Function, after: Function, kind: ChangeKind) -> bool:
    """Whether *before* became *after* by one of the proven edits and no other.

    The library may call an override of a virtual function compiled against the
    old declaration. It leaves a new result unset and reads an argument that is
    no longer passed; a word that changes its type is in the same register.
    """
    virtual = before.is_virtual or after.is_virtual
    old = [(p.name, p.type) for p in before.params]
    new = [(p.name, p.type) for p in after.params]
    left, right = before.return_type, after.return_type
    if kind is ChangeKind.FUNC_RETURN_CHANGED:
        same_slots = len(old) == len(new) and all(
            before_type == after_type
            and (before_name == after_name or not before_name or not after_name)
            for (before_name, before_type), (after_name, after_type) in zip(old, new)
        )
        return same_slots and (
            (left == "void" and not virtual) or swaps_word_and_pointer(left, right)
        )
    if left != right:
        return False
    if len(old) == len(new) + 1 and not virtual:
        remaining = {name for name, _ in new}
        return [p for p in old if p[0] in remaining] == new
    if len(old) != len(new):
        return False
    edits = [(a, b) for a, b in zip(old, new, strict=True) if a != b]
    if len(edits) != 1:
        return False
    (old_name, old_type), (new_name, new_type) = edits[0]
    return old_name == new_name and swaps_word_and_pointer(old_type, new_type)


def _observed(snapshot: AbiSnapshot, symbol: str) -> bool:
    fn = snapshot.function_map[symbol]
    convention = (snapshot.ast_toolchain or {}).get(GCC_C_CALL_ABI_PREFIX + symbol)
    return (
        is_header_declared(fn)
        and is_binary_exported(fn)
        and convention in (None, "sysv_abi")
    )


def _same_slot(change: Change, before: Function, after: Function) -> bool:
    """Bind an extra observation to the actual depths in the proved edit.

    Removing a parameter can change several positional comparisons at once.
    A different position or a conflicting depth has no proof.
    """
    if change.kind is ChangeKind.RETURN_POINTER_LEVEL_CHANGED:
        old_depth, new_depth = before.return_pointer_depth, after.return_pointer_depth
    elif change.kind is ChangeKind.PARAM_POINTER_LEVEL_CHANGED:
        i = change.parameter_index
        if i is None or not 0 <= i < min(len(before.params), len(after.params)):
            return False
        old_depth, new_depth = (
            before.params[i].pointer_depth,
            after.params[i].pointer_depth,
        )
    else:
        return False
    return old_depth != new_depth and (change.old_value, change.new_value) == (
        str(old_depth),
        str(new_depth),
    )


def _harmless_result(before: Function, after: Function) -> bool:
    """Whether only the result changed, to one the old caller may ignore or
    reads from the same register."""
    if not _single_edit(before, after, ChangeKind.FUNC_RETURN_CHANGED) or (
        before.is_variadic,
        before.is_static,
    ) != (after.is_variadic, after.is_static):
        return False
    if before.return_type != "void" or before.return_pointer_depth:
        return True  # the word swap
    return after.return_pointer_depth > 0 or returns_scalar_register(
        after.return_type_abi_fact, after.return_type
    )


def _default_convention(snapshot: AbiSnapshot, symbol: str) -> bool:
    """Whether debug info states no calling convention but the platform's."""
    debug = snapshot.declarations.debug_advanced
    stated = {} if debug is None else debug.calling_conventions
    return stated.get(symbol, "normal") == "normal"


def _proven_by_debug_info(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> dict[str, ChangeKind]:
    """The exported functions whose debug info shows a harmless new result."""
    if any(s.from_headers or abi_of(s) != SYSV_AMD64 for s in (old, new)):
        return {}
    kinds: dict[str, set[ChangeKind]] = {}
    for change in changes:
        if change.kind in SIGNATURE_KINDS:
            kinds.setdefault(change.symbol, set()).add(change.kind)
    counts = [Counter(f.mangled for f in s.declarations.functions) for s in (old, new)]
    return {
        symbol: ChangeKind.FUNC_RETURN_CHANGED
        for symbol, found in kinds.items()
        if found == {ChangeKind.FUNC_RETURN_CHANGED}
        and all(count[symbol] == 1 for count in counts)
        and all(
            is_binary_exported(s.function_map[symbol])
            and _default_convention(s, symbol)
            for s in (old, new)
        )
        and _harmless_result(old.function_map[symbol], new.function_map[symbol])
    }


def _ordinary_entry(side: AbiSnapshot, symbol: str) -> bool:
    if side.pe is None:
        return darwin_arm64_export(side, symbol, data=False)
    exp = side.pe.export_map.get(symbol)
    return bool(
        mingw_amd64_headers(side)
        and exp
        and not exp.forwarder
        and exp.sym_type == PeSymbolType.EXPORTED
    )


def _compiled_result_matches(
    side: AbiSnapshot, symbol: str, result: str, fn: Function
) -> bool:
    layout = side.declarations.debug_layout
    if side.macho and (
        not layout or not (layout.has_dwarf or layout.function_signatures)
    ):
        return True
    if (
        not layout
        or not layout.function_signatures
        or layout.base_types.get("int") != 4
    ):
        return False
    die = layout.function_signatures.get(symbol)
    if (
        not die
        or die.name != symbol
        or die.is_variadic is not False
        or die.return_type != result
        or die.return_pointer_depth
        or len(fn.params) != len(die.params)
        or any(
            p.pointer_depth != arg.pointer_depth
            or (arg.pointer_depth == 0 and p.type_name != arg.type)
            for p, arg in zip(die.params, fn.params)
        )
    ):
        return False
    return True


def _ignored_integer_result(symbol: str, old: AbiSnapshot, new: AbiSnapshot) -> bool:
    """A C void caller ignores a new status in volatile EAX (Win64) or W0 (Darwin arm64).

    The Darwin C contract fixes argument positions for int and pointer
    slots. Check the subprogram DIEs as well when debug data was supplied.
    The MinGW path always requires the independent compiled signatures.
    """
    params = []
    for side, result in ((old, "void"), (new, "int")):
        fn = side.function_map.get(symbol)
        if (
            side.language_profile != "c"
            or not _ordinary_entry(side, symbol)
            or not _default_convention(side, symbol)
            or not fn
            or not is_binary_exported(fn)
            or not is_header_declared(fn)
            or fn.name != symbol
            or fn.contract_attributes != []
            or fn.is_variadic is not False
            or fn.return_type != result
            or fn.return_pointer_depth
            or fn.is_static
        ):
            return False
        slots = [(p.name, p.type, p.pointer_depth) for p in fn.params]
        if any(
            (name, depth) != ("int", 0) and not (side.macho and depth == 1)
            for _, name, depth in slots
        ):
            return False
        params.append(slots)
        if not _compiled_result_matches(side, symbol, result, fn):
            return False
    return params[0] == params[1]


def _proven_by_headers(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> dict[str, ChangeKind]:
    if (old.pe and new.pe) or (old.macho and new.macho):
        signature_counts = Counter(
            c.symbol for c in changes if c.kind in SIGNATURE_KINDS
        )
        return {
            c.symbol: c.kind
            for c in changes
            if c.kind is ChangeKind.FUNC_RETURN_CHANGED
            and signature_counts[c.symbol] == 1
            and _ignored_integer_result(c.symbol, old, new)
        }
    if not all(_linux_lp64(s) for s in (old, new)):
        return {}
    records = [
        record
        for record in call_axis_shadow(old, new, changes)
        if record.axis.status is AxisStatus.PRESERVED and len(record.kinds) == 1
    ]
    if not records:
        return {}
    counts = [Counter(f.mangled for f in s.declarations.functions) for s in (old, new)]
    proven: dict[str, ChangeKind] = {}
    for record in records:
        symbol = record.symbol
        if any(c[symbol] != 1 for c in counts) or not all(
            _observed(s, symbol) for s in (old, new)
        ):
            continue
        kind = record.kinds[0]
        if _single_edit(old.function_map[symbol], new.function_map[symbol], kind):
            proven[symbol] = kind
    return proven


def record_preserved_calls(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> None:
    """Record the proof before suppression. Never read a serialized report."""
    if not any(change.kind in SIGNATURE_KINDS for change in changes):
        return
    proven = _proven_by_headers(changes, old, new) or _proven_by_debug_info(
        changes, old, new
    )
    for change in changes:
        symbol = change.symbol
        if symbol in proven:
            change.binary_preserved = change.kind is proven[symbol] or _same_slot(
                change, old.function_map[symbol], new.function_map[symbol]
            )
