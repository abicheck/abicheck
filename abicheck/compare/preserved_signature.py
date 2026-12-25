# SPDX-License-Identifier: Apache-2.0
"""Attach ADR-094 D8 evidence to precisely the E13/E14 signature edits, and to a
reordering that moves no argument to another register."""

from __future__ import annotations

from collections import Counter

from ..model.cc_attributes import GCC_C_CALL_ABI_PREFIX, header_default_callback_abi
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Function
from ..model.snapshot import AbiSnapshot
from ..model.surface_facts import is_binary_exported, is_header_declared
from .call_axis_shadow import SIGNATURE_KINDS, call_axis_shadow
from .call_interface import AxisStatus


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


def _word_swap(left: str, right: str) -> bool:
    # A pointer to a different data type can change the pointee contract.
    # Equal register widths alone do not justify that edit.
    forms = {" ".join(text.replace("*", " *").split()) for text in (left, right)}
    return "void *" in forms and bool(
        forms & {"long", "long int", "signed long", "signed long int"}
    )


def _single_edit(before: Function, after: Function, kind: ChangeKind) -> bool:
    old = [(p.name, p.type) for p in before.params]
    new = [(p.name, p.type) for p in after.params]
    left, right = before.return_type, after.return_type
    if kind is ChangeKind.FUNC_RETURN_CHANGED:
        return old == new and (left == "void" or _word_swap(left, right))
    if left != right:
        return False
    if len(old) == len(new) + 1:
        remaining = {name for name, _ in new}
        return [p for p in old if p[0] in remaining] == new
    if len(old) != len(new):
        return False
    if old != new and sorted(old) == sorted(new):
        # Reordered: the call axis found each name in its old register, which
        # holds when no two parameters of one register class traded places.
        return True
    edits = [(a, b) for a, b in zip(old, new, strict=True) if a != b]
    if len(edits) != 1:
        return False
    (old_name, old_type), (new_name, new_type) = edits[0]
    return old_name == new_name and _word_swap(old_type, new_type)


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


def record_preserved_calls(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> None:
    """Record the proof before suppression. Never read a serialized report."""
    if not any(change.kind in SIGNATURE_KINDS for change in changes):
        return
    if not all(_linux_lp64(s) for s in (old, new)):
        return
    records = [
        record
        for record in call_axis_shadow(old, new, changes)
        if record.axis.status is AxisStatus.PRESERVED and len(record.kinds) == 1
    ]
    if not records:
        return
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
    for change in changes:
        symbol = change.symbol
        if symbol in proven:
            change.call_preserved = change.kind is proven[symbol] or _same_slot(
                change, old.function_map[symbol], new.function_map[symbol]
            )
