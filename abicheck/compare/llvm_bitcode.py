# SPDX-License-Identifier: Apache-2.0
"""Compare definitions and referenced declarations in standalone LLVM modules."""

from __future__ import annotations

from ..detector_registry import registry
from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.llvm_bitcode import (
    LlvmBitcodeModule,
    LlvmFunctionAbi,
    LlvmGlobalAbi,
    LlvmObjectLayout,
    LlvmValueAbi,
)
from ..model.snapshot import AbiSnapshot

# LLVMLinkage values for external/DLL-export, and the linkonce/weak families.
# Common and external-weak declarations have different linker semantics.
_BINDING = {
    **dict.fromkeys((0, 11), "GLOBAL"),
    **dict.fromkeys((2, 3, 4, 5, 6), "WEAK"),
}
# These definitions are emitted even when the module does not reference them.
_NATIVE_EXPORT_LINKAGES = frozenset({0, 5, 6})
_VISIBILITY = {0: "DEFAULT", 1: "HIDDEN", 2: "PROTECTED"}


def _slot_spelling(slot: LlvmValueAbi) -> str:
    attributes = " ".join(
        name if value == 0 else f"{name}({value})" for name, value in slot.attributes
    )
    spelling = f"{slot.spelling} {attributes}" if attributes else slot.spelling
    layouts = ", ".join(
        f"{name} {_layout_spelling(layout)}" for name, layout in slot.layouts
    )
    return f"{spelling} [{layouts}]" if layouts else spelling


def _slot_changed(before: LlvmValueAbi, after: LlvmValueAbi) -> bool:
    if (before.spelling, before.attributes) != (after.spelling, after.attributes):
        return True
    old, new = dict(before.layouts), dict(after.layouts)
    return any(old[key] != new[key] for key in old.keys() & new.keys())


def _parameters(function: LlvmFunctionAbi) -> str:
    slots = [_slot_spelling(slot) for slot in function.parameters]
    if function.variadic:
        slots.append("...")
    return "(" + ", ".join(slots) + ")"


def _binding_change(name: str, before: int, after: int) -> Change | None:
    old, new = _BINDING.get(before), _BINDING.get(after)
    if old is None or new is None or old == new:
        return None
    kind = (
        ChangeKind.SYMBOL_BINDING_STRENGTHENED
        if new == "GLOBAL"
        else ChangeKind.SYMBOL_BINDING_CHANGED
    )
    return make_change(
        kind,
        symbol=name,
        old=old,
        new=new,
        description=f"LLVM definition binding for {name} changed from {old} to {new}.",
    )


def _native_export_visibility_change(
    name: str,
    before: LlvmFunctionAbi | LlvmGlobalAbi,
    after: LlvmFunctionAbi | LlvmGlobalAbi,
    removed: ChangeKind,
    added: ChangeKind,
) -> Change | None:
    if (
        before.linkage not in _NATIVE_EXPORT_LINKAGES
        or after.linkage not in _NATIVE_EXPORT_LINKAGES
        or before.visibility not in _VISIBILITY
        or after.visibility not in _VISIBILITY
        or (before.visibility == 1) == (after.visibility == 1)
    ):
        return None
    return make_change(
        removed if after.visibility == 1 else added,
        symbol=name,
        old=_VISIBILITY[before.visibility],
        new=_VISIBILITY[after.visibility],
        description=f"LLVM visibility changed native ELF export eligibility for {name}.",
    )


def _type_changes(
    name: str,
    before: LlvmFunctionAbi,
    after: LlvmFunctionAbi,
    *,
    imported: bool = False,
) -> list[Change]:
    changes = []
    if _slot_changed(before.result, after.result):
        changes.append(
            make_change(
                ChangeKind.FUNC_RETURN_CHANGED,
                symbol=name,
                old=_slot_spelling(before.result),
                new=_slot_spelling(after.result),
                description=f"LLVM import {name} changed its return ABI."
                if imported
                else None,
            )
        )
    if (
        before.variadic != after.variadic
        or len(before.parameters) != len(after.parameters)
        or any(
            _slot_changed(old, new)
            for old, new in zip(before.parameters, after.parameters, strict=True)
        )
    ):
        changes.append(
            make_change(
                ChangeKind.FUNC_PARAMS_CHANGED,
                symbol=name,
                old=_parameters(before),
                new=_parameters(after),
                description=f"LLVM import {name} changed its parameter ABI."
                if imported
                else None,
            )
        )
    if before.calling_convention != after.calling_convention:
        changes.append(
            make_change(
                ChangeKind.CALLING_CONVENTION_CHANGED,
                symbol=name,
                old=str(before.calling_convention),
                new=str(after.calling_convention),
                description=(
                    f"LLVM import {name} changed its calling convention."
                    if imported
                    else f"LLVM calling convention changed for {name}."
                ),
            )
        )
    if not imported and (
        binding := _binding_change(name, before.linkage, after.linkage)
    ):
        changes.append(binding)
    return changes


def _import_changes(
    before: LlvmBitcodeModule, after: LlvmBitcodeModule
) -> list[Change]:
    previous, current = before.declarations, after.declarations
    if previous is None or current is None:
        return []
    return [
        change
        for name in sorted(
            before.referenced_declarations & after.referenced_declarations
        )
        if not name.startswith("llvm.")
        for change in _type_changes(name, previous[name], current[name], imported=True)
    ]


def _object_type(value: LlvmGlobalAbi) -> tuple[str, int, int]:
    return value.spelling, value.address_space, value.thread_local_mode


def _object_spelling(value: LlvmGlobalAbi, layout: LlvmObjectLayout | None) -> str:
    spelling = (
        f"{value.spelling} addrspace({value.address_space}) "
        f"thread_local_mode({value.thread_local_mode})"
    )
    if layout is not None:
        return f"{spelling}, {_layout_spelling(layout)}"
    return spelling


def _layout_spelling(layout: LlvmObjectLayout) -> str:
    return (
        f"size {layout.size_bytes} bytes, "
        f"ABI alignment {layout.alignment_bytes}, layout {layout.members}"
    )


def _matched_object_changes(
    name: str,
    before: LlvmGlobalAbi,
    after: LlvmGlobalAbi,
    old_layout: LlvmObjectLayout | None,
    new_layout: LlvmObjectLayout | None,
    *,
    imported: bool = False,
) -> list[Change]:
    changes = []
    role = "LLVM global import" if imported else "LLVM global"
    layout_changed = (
        old_layout is not None and new_layout is not None and old_layout != new_layout
    )
    if _object_type(before) != _object_type(after) or layout_changed:
        changes.append(
            make_change(
                ChangeKind.VAR_TYPE_CHANGED,
                symbol=name,
                old=_object_spelling(before, old_layout),
                new=_object_spelling(after, new_layout),
                description=f"{role} {name} changed its data ABI."
                if imported
                else None,
            )
        )
    if before.constant != after.constant:
        kind = (
            ChangeKind.VAR_BECAME_CONST if after.constant else ChangeKind.VAR_LOST_CONST
        )
        changes.append(
            make_change(
                kind,
                symbol=name,
                description=f"{role} constant qualification changed for {name}.",
            )
        )
    if before.alignment and after.alignment and before.alignment != after.alignment:
        changes.append(
            make_change(
                ChangeKind.VAR_ALIGNMENT_CHANGED,
                symbol=name,
                old=str(8 * before.alignment),
                new=str(8 * after.alignment),
                description=f"Declared {role} alignment changed for {name}.",
            )
        )
    if not imported and (
        binding := _binding_change(name, before.linkage, after.linkage)
    ):
        changes.append(binding)
    return changes


def _global_import_changes(
    old: LlvmBitcodeModule, new: LlvmBitcodeModule
) -> list[Change]:
    previous, current = old.global_imports, new.global_imports
    if previous is None or current is None:
        return []
    before_layouts, after_layouts = previous.layouts or {}, current.layouts or {}
    return [
        change
        for name in sorted(previous.referenced & current.referenced)
        if not name.startswith("llvm.")
        for change in _matched_object_changes(
            name,
            previous.objects[name],
            current.objects[name],
            before_layouts.get(name),
            after_layouts.get(name),
            imported=True,
        )
    ]


def _object_changes(
    old: LlvmBitcodeModule, new: LlvmBitcodeModule, native_elf_visibility: bool
) -> list[Change]:
    if old.globals is None or new.globals is None:
        return []
    previous = {
        name: item for name, item in old.globals.items() if item.externally_linkable
    }
    current = {
        name: item for name, item in new.globals.items() if item.externally_linkable
    }
    old_layouts = old.global_layouts or {}
    new_layouts = new.global_layouts or {}
    old_initializers = (old.literal_initializers or {}) | (
        old.symbolic_initializers or {}
    )
    new_initializers = (new.literal_initializers or {}) | (
        new.symbolic_initializers or {}
    )
    changes = [
        make_change(
            ChangeKind.VAR_REMOVED,
            symbol=name,
            description=f"Linkable LLVM global removed: {name}",
        )
        for name in sorted(previous.keys() - current.keys())
    ]
    changes.extend(
        make_change(
            ChangeKind.VAR_ADDED,
            symbol=name,
            description=f"Linkable LLVM global added: {name}",
        )
        for name in sorted(current.keys() - previous.keys())
    )
    for name in sorted(previous.keys() & current.keys()):
        changes.extend(
            _matched_object_changes(
                name,
                previous[name],
                current[name],
                old_layouts.get(name),
                new_layouts.get(name),
            )
        )
        if native_elf_visibility and (
            visibility := _native_export_visibility_change(
                name,
                previous[name],
                current[name],
                ChangeKind.VAR_VISIBILITY_CHANGED,
                ChangeKind.VAR_EXPORT_ADDED,
            )
        ):
            changes.append(visibility)
        before_value, after_value = (
            old_initializers.get(name),
            new_initializers.get(name),
        )
        if (
            before_value is not None
            and after_value is not None
            and before_value != after_value
            and _object_type(previous[name]) == _object_type(current[name])
        ):
            changes.append(
                make_change(
                    ChangeKind.VAR_VALUE_CHANGED,
                    symbol=name,
                    old=before_value,
                    new=after_value,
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
    # The x86-64 Linux lowering exposes this boundary in .dynsym. The
    # SPIR-V translator can keep LinkageAttributes Export on a hidden IR value.
    target_parts = before.target.split("-")
    native_elf_visibility = target_parts[0] == "x86_64" and "linux" in target_parts
    for name in sorted(previous.keys() & current.keys()):
        changes.extend(_type_changes(name, previous[name], current[name]))
        if native_elf_visibility and (
            visibility := _native_export_visibility_change(
                name,
                previous[name],
                current[name],
                ChangeKind.FUNC_VISIBILITY_CHANGED,
                ChangeKind.FUNC_EXPORT_ADDED,
            )
        ):
            changes.append(visibility)
    return (
        changes
        + _import_changes(before, after)
        + _global_import_changes(before, after)
        + _object_changes(before, after, native_elf_visibility)
    )
