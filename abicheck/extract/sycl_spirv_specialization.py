# SPDX-License-Identifier: Apache-2.0
"""Associate specialization IDs with the OpenCL kernels using their values."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from graphlib import CycleError, TopologicalSorter

from .sycl_spirv_arguments import (
    _DECORATE,
    _ENTRY_POINT,
    _FUNCTION,
    _FUNCTION_END,
    _GROUP_DECORATE,
    _GROUP_MEMBER_DECORATE,
    _MEMORY_MODEL,
    _instructions,
    _kernel_entry,
    _spirv_order,
    _spirv_string,
)
from .sycl_spirv_local_memory import (
    LOCAL_MEMORY_TYPE_OPS,
    LocalMemoryTypes,
    LocalSpecializationMemory,
)

_SCALAR_SPEC_CONSTANTS = {48: 2, 49: 2, 50: 3}  # True, False, literal
_SPEC_CONSTANT_COMPOSITE, _SPEC_CONSTANT_OP = 51, 52
_TYPE_INT, _CONSTANT, _CONSTANT_COMPOSITE, _CONSTANT_NULL = 21, 43, 44, 46
_SPEC_ID = 1
_EXT_INST_IMPORT, _EXT_INST = 11, 12
_EXT_INST_WITH_FORWARD_REFS = 4433
_CALL, _STORE, _COPY_OBJECT, _LABEL, _RETURN_VALUE = 57, 62, 83, 248, 254
_VECTOR_EXTRACT_DYNAMIC, _COMPOSITE_EXTRACT = 77, 81
_BITWISE_AND = 199
_PHI = 245
_MAX_PHI_ORIGINS = 8
_MAX_VECTOR_LANES = 16  # OpenCL SPIR-V Vector16 capability.
_ENQUEUE_KERNEL = 292
_ALIAS_DECLARATIONS = {5911, 5912, 5913}  # Intel alias domain, scope, and scope list
_SCALAR_CONVERSIONS = frozenset(range(109, 117)) | {
    124
}  # ConvertFToU..QuantizeToF16, Bitcast
_NUMERIC_UNARY = {126, 127, 200}  # SNegate, FNegate, Not
_NUMERIC_BINARY = frozenset(range(128, 142)) | frozenset(
    range(194, 200)
)  # IAdd..FMod, ShiftRightLogical..BitwiseAnd
# Debug, module declarations, and literal decorations do not use a value.
_METADATA = {
    0,
    2,
    3,
    4,
    5,
    6,
    7,
    8,
    10,
    _EXT_INST_IMPORT,
    _MEMORY_MODEL,
    _ENTRY_POINT,
    16,
    17,
    _DECORATE,
    72,
    317,
    330,
} | _ALIAS_DECLARATIONS
# Core type declarations refer to types and literals, except for the length
# of OpTypeArray. Ordinary scalar constants carry literals rather than IDs.
_NON_VALUE_GLOBALS = (frozenset(range(19, 40)) - {28}) | {41, 42, 43, 46}


@dataclass
class _FunctionUses:
    calls: set[int] = field(default_factory=set)
    values: set[int] = field(default_factory=set)
    unknown: set[int] = field(default_factory=set)
    has_body: bool = False
    opaque: bool = False


@dataclass(frozen=True)
class _SpecializationValues:
    leaves: dict[int, set[int]]
    composites: dict[int, tuple[int, ...]]
    integer_literals: dict[int, int]
    composite_types: dict[int, int]
    memory_types: LocalMemoryTypes
    merges: dict[int, tuple[int, ...]]
    integer_masks: dict[int, int]

    def element(self, value: int, indices: tuple[int, ...]) -> int | None:
        for index in indices:
            parts = self.composites.get(value, ())
            if index >= len(parts):
                return None
            value = parts[index]
        return value


def _constant_projection(
    args: tuple[int, ...],
) -> tuple[int, tuple[int, ...]] | None:
    if len(args) >= 5 and args[2] == _COMPOSITE_EXTRACT:
        return args[3], args[4:]
    return None


def _specialization_results(
    data: bytes, order: str, spec_ids: set[int]
) -> _SpecializationValues | None:
    results: dict[int, int] = {}
    scalars: set[int] = set()
    composites: dict[int, tuple[int, ...]] = {}
    projections: dict[int, tuple[int, tuple[int, ...]]] = {}
    integer_types: dict[int, int] = {}
    integer_literals: dict[int, int] = {}
    composite_types: dict[int, int] = {}
    memory_types = LocalMemoryTypes()
    merges: dict[int, tuple[int, ...]] = {}
    bitwise_operands: dict[int, tuple[int, int]] = {}
    for op, start, end in _instructions(data, order):
        count = (end - start) // 4
        if op == _DECORATE and count == 3:
            result, decoration, spec_id = struct.unpack_from(order + "III", data, start)
            memory_types.observe(op, (result, decoration, spec_id))
            if decoration == _SPEC_ID and spec_id in spec_ids:
                if result in results:
                    return None
                results[result] = spec_id
        elif op in _SCALAR_SPEC_CONSTANTS and count >= _SCALAR_SPEC_CONSTANTS[op]:
            scalars.add(struct.unpack_from(order + "I", data, start + 4)[0])
        elif op in (_CONSTANT_COMPOSITE, _SPEC_CONSTANT_COMPOSITE):
            if count < 3:
                return None
            type_id, result, *parts = struct.unpack_from(
                f"{order}{count}I", data, start
            )
            if result in composites:
                return None
            composites[result] = tuple(parts)
            composite_types[result] = type_id
        elif op == _SPEC_CONSTANT_OP:
            args = struct.unpack_from(f"{order}{count}I", data, start)
            if projection := _constant_projection(args):
                result = args[1]
                if result in projections:
                    return None
                projections[result] = projection
        elif op == _PHI and 4 <= count <= 2 + 2 * _MAX_PHI_ORIGINS and count % 2 == 0:
            result_type, result, *incoming = struct.unpack_from(
                f"{order}{count}I", data, start
            )
            origins = tuple(dict.fromkeys(incoming[::2]))
            if all(composite_types.get(origin) == result_type for origin in origins):
                if result in merges:
                    return None
                merges[result] = origins
        elif op == _TYPE_INT and count == 3:
            result, width, _ = struct.unpack_from(order + "III", data, start)
            if 0 < width <= 64:
                integer_types[result] = width
        elif op in (_CONSTANT, _CONSTANT_NULL) and count >= 2:
            type_id, result = struct.unpack_from(order + "II", data, start)
            if width := integer_types.get(type_id):
                if op == _CONSTANT_NULL and count == 2:
                    integer_literals[result] = 0
                elif op == _CONSTANT and count == 2 + (width + 31) // 32:
                    words = struct.unpack_from(f"{order}{count - 2}I", data, start + 8)
                    number = sum(word << (32 * i) for i, word in enumerate(words))
                    integer_literals[result] = number & ((1 << width) - 1)
        elif op == _BITWISE_AND and count == 4:
            _, result, lhs, rhs = struct.unpack_from(order + "IIII", data, start)
            if result in bitwise_operands:
                return None
            bitwise_operands[result] = (lhs, rhs)
        elif op in LOCAL_MEMORY_TYPE_OPS:
            memory_types.observe(
                op, struct.unpack_from(f"{order}{count}I", data, start)
            )
        elif op in (_GROUP_DECORATE, _GROUP_MEMBER_DECORATE):
            return None
    if (
        not results.keys() <= scalars
        or len(results) != len(spec_ids)
        or set(results.values()) != spec_ids
        or not scalars.isdisjoint(composites)
        or not projections.keys().isdisjoint(composites)
        or not projections.keys().isdisjoint(scalars)
        or not merges.keys().isdisjoint(
            scalars | composites.keys() | projections.keys()
        )
        or not integer_literals.keys().isdisjoint(bitwise_operands)
        or not (integer_literals.keys() | bitwise_operands.keys()).isdisjoint(
            scalars | composites.keys() | projections.keys() | merges.keys()
        )
    ):
        return None
    leaves = {result: {spec_id} for result, spec_id in results.items()}
    values = _SpecializationValues(
        leaves, composites, integer_literals, composite_types, memory_types, {}, {}
    )
    derived = composites.keys() | projections.keys()
    graph = TopologicalSorter(
        {
            result: {part for part in parts if part in derived}
            for result, parts in composites.items()
        }
    )
    for result, (source, _) in projections.items():
        graph.add(result, source)
    budget = len(data) // 4
    for result in graph.static_order():
        if result in projections:
            source, indices = projections[result]
            if source not in composites and source not in leaves:
                continue
            member = values.element(source, indices)
            if member is None:
                return None
            if member in leaves:
                leaves[result] = leaves[member]
            if member in composites:
                composites[result] = composites[member]
                composite_types[result] = composite_types[member]
            if member in integer_literals:
                integer_literals[result] = integer_literals[member]
            continue
        for part in composites.get(result, ()):
            if used := leaves.get(part):
                budget -= len(used)
                if budget < 0:
                    return None
                leaves.setdefault(result, set()).update(used)
    values.merges.update(
        (result, tracked)
        for result, origins in merges.items()
        if (tracked := tuple(origin for origin in origins if origin in leaves))
    )
    for result, operands in bitwise_operands.items():
        for operand in operands:
            mask = integer_literals.get(operand)
            if mask is not None and mask < _MAX_VECTOR_LANES:
                values.integer_masks[result] = mask
                break
    return values


def _value_operands(op: int, args: tuple[int, ...]) -> tuple[int, ...]:
    if op == _STORE:
        return args[1:2]
    if op == _COPY_OBJECT or op in _SCALAR_CONVERSIONS or op in _NUMERIC_UNARY:
        return args[2:3]
    if op in _NUMERIC_BINARY:
        return args[2:4]
    if op == _RETURN_VALUE:
        return args[:1]
    if op == _CALL:
        return args[3:]
    if op == _PHI and len(args) >= 4 and len(args) % 2 == 0:
        return args[2::2]  # Incoming labels occupy the other half of the pairs.
    return ()


def _record_projection(
    active: _FunctionUses,
    values: _SpecializationValues,
    source: int,
    indices: tuple[int, ...],
) -> None:
    for origin in values.merges.get(source, (source,)):
        if origin not in values.leaves:
            continue
        member = values.element(origin, indices)
        if member is None:
            active.unknown.add(origin)
        elif member in values.leaves:
            active.values.add(member)


def _record_dynamic_projection(
    active: _FunctionUses, values: _SpecializationValues, source: int, index: int
) -> None:
    if index in values.leaves:
        active.values.add(index)
    if (literal := values.integer_literals.get(index)) is not None:
        _record_projection(active, values, source, (literal,))
        return
    mask = values.integer_masks.get(index)
    for origin in values.merges.get(source, (source,)):
        if origin not in values.leaves:
            continue
        parts = values.composites.get(origin, ())
        if mask is None or mask >= len(parts):
            active.values.add(origin)
            continue
        # Bitwise AND allows only indices whose set bits are in the mask.
        active.values.update(
            parts[lane]
            for lane in range(mask + 1)
            if lane & mask == lane and parts[lane] in values.leaves
        )


def _local_storage_values(
    values: _SpecializationValues, memory: LocalSpecializationMemory
) -> set[int]:
    used = set()
    for stored, paths in memory.selected():
        if paths is None:
            used.add(stored)
            continue
        members = {values.element(stored, path) for path in paths}
        if None in members:
            used.add(stored)
        else:
            used.update(
                member
                for member in members
                if member is not None and member in values.leaves
            )
    return used


def _module_uses(
    data: bytes, order: str, values: _SpecializationValues
) -> tuple[dict[str, int], dict[int, _FunctionUses], set[int]] | None:
    entries: dict[str, int] = {}
    functions: dict[int, _FunctionUses] = {}
    unknown: set[int] = set()
    imports: dict[int, str] = {}
    ids = set(values.leaves)
    local_composites = {
        value: type_id
        for value, type_id in values.composite_types.items()
        if value in ids
    }
    memory: LocalSpecializationMemory | None = None
    memory_budget = len(data) // 4
    active: _FunctionUses | None = None
    opencl = False
    for op, start, end in _instructions(data, order):
        if op == _ENTRY_POINT:
            if entry := _kernel_entry(data, order, start, end):
                name, function = entry
                if name in entries:
                    return None
                entries[name] = function
        elif op == _EXT_INST_IMPORT:
            name = _spirv_string(data[start + 4 : end], order)
            result = struct.unpack_from(order + "I", data, start)[0]
            if result in imports:
                return None
            imports[result] = name
        elif op == _MEMORY_MODEL:
            opencl = end - start == 8 and struct.unpack_from(
                order + "II", data, start
            ) in ((1, 2), (2, 2))
        elif op == _FUNCTION:
            if active is not None or end - start != 16:
                return None
            function = struct.unpack_from(order + "I", data, start + 4)[0]
            if function in functions:
                return None
            active = functions[function] = _FunctionUses()
            if local_composites:
                memory = LocalSpecializationMemory(
                    values.memory_types,
                    values.integer_literals,
                    local_composites,
                    memory_budget,
                )
        elif op == _FUNCTION_END:
            if active is None or start != end:
                return None
            if memory is not None:
                active.values.update(_local_storage_values(values, memory))
                memory_budget = memory.budget
                memory = None
            active = None
        elif op not in _METADATA and op not in _SCALAR_SPEC_CONSTANTS:
            args = struct.unpack_from(f"{order}{(end - start) // 4}I", data, start)
            extended = op in (_EXT_INST, _EXT_INST_WITH_FORWARD_REFS)
            import_name = (
                imports.get(args[2], "") if extended and len(args) >= 4 else ""
            )
            # Non-semantic sets can refer to constants for debug information.
            if import_name.startswith("NonSemantic."):
                continue
            if op == _PHI and len(args) >= 2 and args[1] in values.merges:
                continue  # The merge's inputs are recorded at its uses.
            mentions = ids.intersection(args)
            if active is None:
                # Composite declarations are already tracked by their result.
                # Other initializers or lengths can hide uses from the kernel.
                if op == _SPEC_CONSTANT_OP and _constant_projection(args) is not None:
                    continue  # The source and literal path were resolved above.
                if (
                    op not in (_CONSTANT_COMPOSITE, _SPEC_CONSTANT_COMPOSITE)
                    and op not in _NON_VALUE_GLOBALS
                ):
                    unknown.update(mentions)
                    if values.merges:
                        unknown.update(values.merges.keys() & args)
                continue
            # We only resolve direct calls and the OpenCL standard intrinsics.
            if (
                op == _ENQUEUE_KERNEL
                or op >= 4096
                or (extended and import_name != "OpenCL.std")
            ):
                active.opaque = True
            if op == _LABEL:
                active.has_body = True
            if op == _CALL:
                if len(args) < 3:
                    return None
                active.calls.add(args[2])
            deferred = memory.observe(op, args) if memory is not None else None
            if values.merges:
                merged_mentions = values.merges.keys() & args
                if (
                    op in (_COMPOSITE_EXTRACT, _VECTOR_EXTRACT_DYNAMIC)
                    and len(args) >= 3
                ):
                    merged_mentions.discard(args[2])  # Projected below.
                for merged in merged_mentions:
                    active.values.update(values.merges[merged])
            if op == _COMPOSITE_EXTRACT:
                if len(args) < 4:
                    return None
                _record_projection(active, values, args[2], args[3:])
                continue  # The remaining operands are literals, types, and result IDs.
            if op == _VECTOR_EXTRACT_DYNAMIC:
                if len(args) != 4:
                    return None
                _record_dynamic_projection(active, values, args[2], args[3])
                continue
            uses = ids.intersection(_value_operands(op, args))
            if deferred is not None:
                mentions.discard(deferred)
                uses.discard(deferred)
            active.values.update(uses)
            # Unknown operand roles are possible references, never positive uses.
            active.unknown.update(mentions - uses)
    if (
        active is not None
        or not opencl
        or not entries
        or not set(entries.values()) <= functions.keys()
    ):
        return None
    return entries, functions, unknown


def read_specialization_uses(
    data: bytes, spec_ids: set[int]
) -> dict[str, set[int] | None] | None:
    """Return the SpecId leaves of values used by each kernel, or None."""
    order = _spirv_order(data)
    if order is None or not spec_ids:
        return None
    try:
        spec_values = _specialization_results(data, order, spec_ids)
        if (
            spec_values is None
            or (module := _module_uses(data, order, spec_values)) is None
        ):
            return None
        entries, functions, unknown = module
        # Call edges point from caller to callee. Collect effects bottom-up.
        graph = TopologicalSorter(
            {name: func.calls for name, func in functions.items()}
        )
        resolved: dict[int, set[int] | None] = {}
        budget = len(data) // 4
        for name in graph.static_order():
            func = functions.get(name)
            if (
                func is None
                or not func.has_body
                or func.opaque
                or func.unknown
                or unknown
            ):
                resolved[name] = None
                continue
            callees = [resolved[callee] for callee in func.calls]
            if any(values is None for values in callees):
                resolved[name] = None
                continue
            known = [values for values in callees if values is not None]
            # Bound transitive work for images with densely connected calls.
            values = [spec_values.leaves[id_] for id_ in func.values]
            budget -= sum(map(len, values)) + sum(map(len, known))
            if budget < 0:
                return None
            resolved[name] = set().union(*values, *known)
        return {name: resolved[function] for name, function in entries.items()}
    except (CycleError, ValueError):
        return None
