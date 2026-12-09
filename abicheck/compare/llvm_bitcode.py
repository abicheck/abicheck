# SPDX-License-Identifier: Apache-2.0
"""Compare the callable ABI of standalone LLVM module definitions."""

from __future__ import annotations

from ..detector_registry import registry
from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.llvm_bitcode import LlvmFunctionAbi, LlvmValueAbi
from ..model.snapshot import AbiSnapshot


def _slot_spelling(slot: LlvmValueAbi) -> str:
    attributes = " ".join(
        name if value == 0 else f"{name}({value})" for name, value in slot.attributes
    )
    return f"{slot.spelling} {attributes}" if attributes else slot.spelling


def _parameters(function: LlvmFunctionAbi) -> str:
    slots = [_slot_spelling(slot) for slot in function.parameters]
    if function.variadic:
        slots.append("...")
    return "(" + ", ".join(slots) + ")"


def _type_changes(
    name: str, before: LlvmFunctionAbi, after: LlvmFunctionAbi
) -> list[Change]:
    changes = []
    if before.result != after.result:
        changes.append(
            make_change(
                ChangeKind.FUNC_RETURN_CHANGED,
                symbol=name,
                old=_slot_spelling(before.result),
                new=_slot_spelling(after.result),
            )
        )
    if (before.parameters, before.variadic) != (after.parameters, after.variadic):
        changes.append(
            make_change(
                ChangeKind.FUNC_PARAMS_CHANGED,
                symbol=name,
                old=_parameters(before),
                new=_parameters(after),
            )
        )
    if before.calling_convention != after.calling_convention:
        changes.append(
            make_change(
                ChangeKind.CALLING_CONVENTION_CHANGED,
                symbol=name,
                old=str(before.calling_convention),
                new=str(after.calling_convention),
                description=f"LLVM calling convention changed for {name}.",
            )
        )
    return changes


@registry.detector("llvm_bitcode")
def _diff_llvm_bitcode(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    before, after = old.llvm_bitcode, new.llvm_bitcode
    if before is None or after is None:
        return []
    if (before.target, before.data_layout) != (after.target, after.data_layout):
        return [
            make_change(
                ChangeKind.TARGET_ISA_CHANGED,
                symbol=old.library,
                old=f"{before.target} {before.data_layout}",
                new=f"{after.target} {after.data_layout}",
                description="LLVM bitcode target triple or data layout changed.",
            )
        ]
    previous = {
        name: f for name, f in before.definitions.items() if f.externally_linkable
    }
    current = {
        name: f for name, f in after.definitions.items() if f.externally_linkable
    }
    changes = [
        make_change(
            ChangeKind.FUNC_REMOVED,
            symbol=name,
            description=f"Linkable LLVM function removed: {name}",
        )
        for name in sorted(previous.keys() - current.keys())
    ]
    changes.extend(
        make_change(
            ChangeKind.FUNC_ADDED,
            symbol=name,
            description=f"Linkable LLVM function added: {name}",
        )
        for name in sorted(current.keys() - previous.keys())
    )
    for name in sorted(previous.keys() & current.keys()):
        changes.extend(_type_changes(name, previous[name], current[name]))
    return changes
