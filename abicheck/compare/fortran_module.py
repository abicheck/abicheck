# SPDX-License-Identifier: Apache-2.0
"""Compare source declarations in Fortran compiler modules."""

from ..detector_registry import registry
from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.fortran_module import (
    FortranArgument,
    FortranCallback,
    FortranMachineProcedure,
    FortranModule,
    FortranProcedure,
    FortranRecord,
)
from ..model.snapshot import AbiSnapshot


@registry.detector("fortran_module")
def _diff_fortran_module(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    before, after = old.fortran_module, new.fortran_module
    if before is None or after is None:
        return []
    old_imports = {f"{before.name}::{name}" for name in before.imports}
    new_imports = {f"{after.name}::{name}" for name in after.imports}
    if before.operators is not None and after.operators is not None:
        old_imports.update(f"{before.name}::{entry.name}" for entry in before.operators)
        new_imports.update(f"{after.name}::{entry.name}" for entry in after.operators)
    names = [
        make_change(kind, symbol=name)
        for kind, names in (
            (ChangeKind.FORTRAN_MODULE_NAME_REMOVED, old_imports - new_imports),
            (ChangeKind.FORTRAN_MODULE_NAME_ADDED, new_imports - old_imports),
        )
        for name in sorted(names)
    ]
    if before.name != after.name:
        return names
    return (
        names
        + _diff_scalar_parameters(before, after)
        + _diff_interfaces(before, after)
        + _diff_machine_procedures(before, after)
        + _diff_records(before, after)
    )


def _machine_shape(procedure: FortranMachineProcedure) -> str:
    arguments = ", ".join(argument or "?" for argument in procedure.arguments)
    if procedure.is_function:
        return f"function({arguments}) -> {procedure.result_type or '?'}"
    return f"subroutine({arguments})"


def _machine_procedure_changed(
    old: FortranMachineProcedure, new: FortranMachineProcedure
) -> bool:
    return (
        old.is_function != new.is_function
        or len(old.arguments) != len(new.arguments)
        or bool(
            old.result_type and new.result_type and old.result_type != new.result_type
        )
        or any(
            left and right and left != right
            for left, right in zip(old.arguments, new.arguments)
        )
    )


def _diff_machine_procedures(
    before: FortranModule, after: FortranModule
) -> list[Change]:
    old = {entry.name: entry for entry in before.machine_procedures}
    new = {entry.name: entry for entry in after.machine_procedures}
    changes = []
    for name in sorted(old.keys() & new.keys()):
        previous, current = old[name], new[name]
        new_flags = dict(current.formal_optionality)
        required = [
            formal
            for formal, optional in previous.formal_optionality
            if optional and new_flags.get(formal) is False
        ]
        if not required and not _machine_procedure_changed(previous, current):
            continue
        old_shape, new_shape = _machine_shape(previous), _machine_shape(current)
        if required:
            formals = ", ".join(required)
            old_shape = f"{old_shape} (optional {formals})"
            new_shape = f"{new_shape} (required {formals})"
        changes.append(
            make_change(
                ChangeKind.FORTRAN_MODULE_PROCEDURE_CHANGED,
                symbol=f"{before.name}::{name}",
                old=old_shape,
                new=new_shape,
            )
        )
    return changes


def _scalar_parameter_literals(module: FortranModule) -> dict[str, str]:
    values = {
        entry.name: f"{entry.value}_{entry.kind}" for entry in module.integer_parameters
    }
    values.update(
        (entry.name, f".{str(entry.value).lower()}._{entry.kind}")
        for entry in module.logical_parameters
    )
    return values


def _diff_scalar_parameters(
    before: FortranModule, after: FortranModule
) -> list[Change]:
    old, new = _scalar_parameter_literals(before), _scalar_parameter_literals(after)
    return [
        make_change(
            ChangeKind.CONSTANT_CHANGED,
            symbol=f"{before.name}::{name}",
            name=f"{before.name}::{name}",
            old=old[name],
            new=new[name],
        )
        for name in sorted(old.keys() & new.keys())
        if old[name] != new[name]
    ]


def _record_components(record: FortranRecord) -> str:
    return ", ".join(
        f"{component.name}: {component.type_spec or '?'}"
        for component in record.components
    )


def _components_changed(old: FortranRecord, new: FortranRecord) -> bool:
    return len(old.components) != len(new.components) or any(
        x.name != y.name
        or bool(x.type_spec and y.type_spec and x.type_spec != y.type_spec)
        for x, y in zip(old.components, new.components, strict=False)
    )


def _diff_record_layout(
    symbol: str, before: FortranRecord, after: FortranRecord
) -> list[Change]:
    old, new = before.layout, after.layout
    if old is None or new is None or old.target != new.target:
        return []
    changes = []
    if old.byte_size != new.byte_size:
        changes.append(
            make_change(
                ChangeKind.TYPE_SIZE_CHANGED,
                symbol=symbol,
                name=symbol,
                old=str(8 * old.byte_size),
                new=str(8 * new.byte_size),
            )
        )
    old_offsets, new_offsets = dict(old.offsets), dict(new.offsets)
    changes.extend(
        make_change(
            ChangeKind.TYPE_FIELD_OFFSET_CHANGED,
            symbol=symbol,
            name=symbol,
            detail=field,
            old=str(8 * old_offsets[field]),
            new=str(8 * new_offsets[field]),
            entity_discriminator=field,
        )
        for field in sorted(old_offsets.keys() & new_offsets.keys())
        if old_offsets[field] != new_offsets[field]
    )
    return changes


def _diff_records(before: FortranModule, after: FortranModule) -> list[Change]:
    old = {record.name: record for record in before.records}
    new = {record.name: record for record in after.records}
    changes = []
    for name in sorted(old.keys() & new.keys()):
        symbol = f"{before.name}::{name}"
        if _components_changed(old[name], new[name]):
            changes.append(
                make_change(
                    ChangeKind.FORTRAN_MODULE_RECORD_COMPONENTS_CHANGED,
                    symbol=symbol,
                    old=_record_components(old[name]),
                    new=_record_components(new[name]),
                )
            )
        changes.extend(_diff_record_layout(symbol, old[name], new[name]))
    return changes


def _procedure_shape(procedure: FortranProcedure) -> str:
    args = ", ".join(
        _argument_shape(
            name,
            procedure.argument_details[index] if procedure.argument_details else None,
        )
        for index, name in enumerate(procedure.arguments)
    )
    result = f" -> {procedure.result_type}" if procedure.result_type else ""
    return f"{procedure.flavor}({args}){result}"


def _argument_shape(name: str, argument: FortranArgument | None) -> str:
    if argument is None:
        return name
    detail = _argument_detail(argument)
    return f"{name}: {detail}" if detail else name


def _argument_detail(argument: FortranArgument) -> str:
    parts = [argument.type_spec, argument.array_shape, *argument.attributes]
    if argument.rank not in (0, None):
        parts.append(f"rank={argument.rank}")
    if callback := argument.callback:
        if callback.flavor == "implicit":
            parts.append("(implicit interface)")
        else:
            formals = ", ".join(
                (_argument_detail(item) or "?") if item is not None else "?"
                for item in callback.arguments
            )
            parts.append(f"{callback.flavor}({formals})")
        if callback.result_type:
            parts.append(f"-> {callback.result_type}")
    return " ".join(part for part in parts if part)


def _callback_break(old: FortranCallback | None, new: FortranCallback | None) -> bool:
    if old is None or new is None:
        return False
    return (
        old.flavor != new.flavor
        or len(old.arguments) != len(new.arguments)
        or bool(
            old.result_type and new.result_type and old.result_type != new.result_type
        )
        or any(
            _argument_break(before, after)
            or (
                before is not None
                and after is not None
                and ("OPTIONAL" in before.attributes)
                != ("OPTIONAL" in after.attributes)
            )
            for before, after in zip(old.arguments, new.arguments, strict=False)
        )
    )


def _argument_break(old: FortranArgument | None, new: FortranArgument | None) -> bool:
    if old is None or new is None:
        return False
    old_flags, new_flags = set(old.attributes), set(new.attributes)
    return (
        bool(old.type_spec and new.type_spec and old.type_spec != new.type_spec)
        or (old.rank is not None and new.rank is not None and old.rank != new.rank)
        or bool(
            old.array_shape and new.array_shape and old.array_shape != new.array_shape
        )
        or old_flags - {"OPTIONAL"} != new_flags - {"OPTIONAL"}
        or ("OPTIONAL" in old_flags and "OPTIONAL" not in new_flags)
        or _callback_break(old.callback, new.callback)
        or (
            "VALUE" in old_flags
            and "OPTIONAL" not in old_flags
            and "OPTIONAL" in new_flags
        )
    )


def _procedure_break(old: FortranProcedure, new: FortranProcedure) -> bool:
    return (
        old.flavor != new.flavor
        or old.arguments != new.arguments[: len(old.arguments)]
        or bool(
            old.result_type and new.result_type and old.result_type != new.result_type
        )
        or any(
            _argument_break(x, y)
            for x, y in zip(old.argument_details, new.argument_details, strict=False)
        )
        or any(
            fact is not None and "OPTIONAL" not in fact.attributes
            for fact in new.argument_details[len(old.arguments) :]
        )
    )


def _diff_interfaces(before: FortranModule, after: FortranModule) -> list[Change]:
    old_procedures = {entry.name: entry for entry in before.procedures}
    new_procedures = {entry.name: entry for entry in after.procedures}
    old_generics = {entry.name: entry.specifics for entry in before.generics}
    new_generics = {entry.name: entry.specifics for entry in after.generics}
    if before.operators is not None and after.operators is not None:
        old_generics.update(
            (entry.name, entry.specifics)
            for entry in before.operators
            if entry.specifics
        )
        new_generics.update(
            (entry.name, entry.specifics)
            for entry in after.operators
            if entry.specifics
        )
    procedures = [
        make_change(
            ChangeKind.FORTRAN_MODULE_PROCEDURE_CHANGED,
            symbol=f"{before.name}::{name}",
            old=_procedure_shape(old_procedures[name]),
            new=_procedure_shape(new_procedures[name]),
        )
        for name in sorted(old_procedures.keys() & new_procedures.keys())
        if _procedure_break(old_procedures[name], new_procedures[name])
    ]
    generics = [
        make_change(
            ChangeKind.FORTRAN_MODULE_GENERIC_MEMBERS_CHANGED,
            symbol=f"{before.name}::{name}",
            old=", ".join(old_generics[name]),
            new=", ".join(new_generics[name]),
        )
        for name in sorted(old_generics.keys() & new_generics.keys())
        if old_generics[name] != new_generics[name]
    ]
    return procedures + generics
