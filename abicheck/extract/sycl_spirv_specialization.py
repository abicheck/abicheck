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
_UNSIGNED_MOD, _BITWISE_AND = 137, 199
_VECTOR_INDEX_OPS = {_UNSIGNED_MOD, _BITWISE_AND}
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
    bounded_indices: dict[int, tuple[int, ...]]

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


@dataclass
class _Declarations:
    spec_ids: set[int]
    results: dict[int, int] = field(default_factory=dict)
    scalars: set[int] = field(default_factory=set)
    composites: dict[int, tuple[int, ...]] = field(default_factory=dict)
    projections: dict[int, tuple[int, tuple[int, ...]]] = field(default_factory=dict)
    integer_types: dict[int, int] = field(default_factory=dict)
    integer_literals: dict[int, int] = field(default_factory=dict)
    composite_types: dict[int, int] = field(default_factory=dict)
    memory_types: LocalMemoryTypes = field(default_factory=LocalMemoryTypes)
    merges: dict[int, tuple[int, ...]] = field(default_factory=dict)
    index_operations: dict[int, tuple[int, int, int]] = field(default_factory=dict)

    def observe(self, op: int, data: bytes, order: str, start: int, end: int) -> None:
        count = (end - start) // 4
        if op in _SCALAR_SPEC_CONSTANTS and count >= _SCALAR_SPEC_CONSTANTS[op]:
            self.scalars.add(struct.unpack_from(order + "I", data, start + 4)[0])
        elif op in (
            _CONSTANT_COMPOSITE,
            _SPEC_CONSTANT_COMPOSITE,
            _SPEC_CONSTANT_OP,
            _PHI,
        ):
            self._composite(op, struct.unpack_from(f"{order}{count}I", data, start))
        elif op in (_TYPE_INT, _CONSTANT, _CONSTANT_NULL) or op in _VECTOR_INDEX_OPS:
            self._integer(op, struct.unpack_from(f"{order}{count}I", data, start))
        elif op == _DECORATE and count == 3:
            result, decoration, spec_id = struct.unpack_from(order + "III", data, start)
            self.memory_types.observe(op, (result, decoration, spec_id))
            if decoration == _SPEC_ID and spec_id in self.spec_ids:
                if result in self.results:
                    raise ValueError("duplicate specialization ID decoration")
                self.results[result] = spec_id
        elif op in LOCAL_MEMORY_TYPE_OPS:
            self.memory_types.observe(
                op, struct.unpack_from(f"{order}{count}I", data, start)
            )
        elif op in (_GROUP_DECORATE, _GROUP_MEMBER_DECORATE):
            raise ValueError("unsupported grouped specialization decorations")

    def _composite(self, op: int, args: tuple[int, ...]) -> None:
        if op in (_CONSTANT_COMPOSITE, _SPEC_CONSTANT_COMPOSITE):
            if len(args) < 3 or args[1] in self.composites:
                raise ValueError("invalid specialization composite")
            type_id, result, *parts = args
            self.composites[result] = tuple(parts)
            self.composite_types[result] = type_id
        elif op == _SPEC_CONSTANT_OP:
            if projection := _constant_projection(args):
                result = args[1]
                if result in self.projections:
                    raise ValueError("duplicate specialization projection")
                self.projections[result] = projection
        elif 4 <= len(args) <= 2 + 2 * _MAX_PHI_ORIGINS and len(args) % 2 == 0:
            self._merge(args)

    def _merge(self, args: tuple[int, ...]) -> None:
        result_type, result, *incoming = args
        origins = tuple(dict.fromkeys(incoming[::2]))
        if all(self.composite_types.get(origin) == result_type for origin in origins):
            if result in self.merges:
                raise ValueError("duplicate specialization merge")
            self.merges[result] = origins

    def _integer(self, op: int, args: tuple[int, ...]) -> None:
        if op == _TYPE_INT and len(args) == 3:
            result, width, _ = args
            if 0 < width <= 64:
                self.integer_types[result] = width
        elif op in (_CONSTANT, _CONSTANT_NULL) and len(args) >= 2:
            self._integer_literal(op, args)
        elif op in _VECTOR_INDEX_OPS and len(args) == 4:
            _, result, lhs, rhs = args
            if result in self.index_operations:
                raise ValueError("duplicate specialization vector index")
            self.index_operations[result] = (op, lhs, rhs)

    def _integer_literal(self, op: int, args: tuple[int, ...]) -> None:
        type_id, result, *words = args
        if width := self.integer_types.get(type_id):
            if op == _CONSTANT_NULL and not words:
                self.integer_literals[result] = 0
            elif op == _CONSTANT and len(words) == (width + 31) // 32:
                number = sum(word << (32 * i) for i, word in enumerate(words))
                self.integer_literals[result] = number & ((1 << width) - 1)

    def valid(self) -> bool:
        if not self.results.keys() <= self.scalars or len(self.results) != len(
            self.spec_ids
        ):
            return False
        if set(self.results.values()) != self.spec_ids:
            return False
        ids = set(self.scalars)
        for group in (
            self.composites,
            self.projections,
            self.merges,
            self.integer_literals,
            self.index_operations,
        ):
            if not ids.isdisjoint(group):
                return False
            ids.update(group)
        return True


def _specialization_results(
    data: bytes, order: str, spec_ids: set[int]
) -> _SpecializationValues | None:
    declarations = _Declarations(spec_ids)
    for op, start, end in _instructions(data, order):
        declarations.observe(op, data, order, start, end)
    if not declarations.valid():
        return None
    leaves = {result: {spec_id} for result, spec_id in declarations.results.items()}
    values = _SpecializationValues(
        leaves,
        declarations.composites,
        declarations.integer_literals,
        declarations.composite_types,
        declarations.memory_types,
        {},
        {},
    )
    if not _resolve_composites(values, declarations.projections, len(data) // 4):
        return None
    values.merges.update(
        (result, tracked)
        for result, origins in declarations.merges.items()
        if (tracked := tuple(origin for origin in origins if origin in leaves))
    )
    _resolve_vector_indices(values, declarations.index_operations)
    return values


def _resolve_composites(
    values: _SpecializationValues,
    projections: dict[int, tuple[int, tuple[int, ...]]],
    budget: int,
) -> bool:
    leaves, composites = values.leaves, values.composites
    derived = composites.keys() | projections.keys()
    graph = TopologicalSorter(
        {
            result: {part for part in parts if part in derived}
            for result, parts in composites.items()
        }
    )
    for result, (source, _) in projections.items():
        graph.add(result, source)
    for result in graph.static_order():
        if result in projections:
            source, indices = projections[result]
            if source not in composites and source not in leaves:
                continue
            member = values.element(source, indices)
            if member is None:
                return False
            if member in leaves:
                leaves[result] = leaves[member]
            if member in composites:
                composites[result] = composites[member]
                values.composite_types[result] = values.composite_types[member]
            if member in values.integer_literals:
                values.integer_literals[result] = values.integer_literals[member]
            continue
        for part in composites.get(result, ()):
            if used := leaves.get(part):
                budget -= len(used)
                if budget < 0:
                    return False
                leaves.setdefault(result, set()).update(used)
    return True


def _resolve_vector_indices(
    values: _SpecializationValues,
    operations: dict[int, tuple[int, int, int]],
) -> None:
    for result, (op, lhs, rhs) in operations.items():
        if op == _UNSIGNED_MOD:
            divisor = values.integer_literals.get(rhs)
            if divisor is not None and 0 < divisor <= _MAX_VECTOR_LANES:
                values.bounded_indices[result] = tuple(range(divisor))
            continue
        for operand in (lhs, rhs):
            mask = values.integer_literals.get(operand)
            if mask is not None and mask < _MAX_VECTOR_LANES:
                # Bitwise AND allows only indices whose set bits are in the mask.
                values.bounded_indices[result] = tuple(
                    lane for lane in range(mask + 1) if lane & mask == lane
                )
                break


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
    indices = values.bounded_indices.get(index)
    for origin in values.merges.get(source, (source,)):
        if origin not in values.leaves:
            continue
        parts = values.composites.get(origin, ())
        if indices is None or indices[-1] >= len(parts):
            active.values.add(origin)
            continue
        active.values.update(
            parts[lane] for lane in indices if parts[lane] in values.leaves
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


def _observe_function_use(
    active: _FunctionUses,
    values: _SpecializationValues,
    op: int,
    args: tuple[int, ...],
    import_name: str,
    extended: bool,
    mentions: set[int],
    memory: LocalSpecializationMemory | None,
) -> None:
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
            raise ValueError("invalid specialization call")
        active.calls.add(args[2])
    deferred = memory.observe(op, args) if memory is not None else None
    _record_instruction_uses(active, values, op, args, mentions, deferred)


def _record_instruction_uses(
    active: _FunctionUses,
    values: _SpecializationValues,
    op: int,
    args: tuple[int, ...],
    mentions: set[int],
    deferred: int | None,
) -> None:
    if values.merges:
        merged_mentions = values.merges.keys() & args
        if op in (_COMPOSITE_EXTRACT, _VECTOR_EXTRACT_DYNAMIC) and len(args) >= 3:
            merged_mentions.discard(args[2])  # Projected below.
        for merged in merged_mentions:
            active.values.update(values.merges[merged])
    if op == _COMPOSITE_EXTRACT:
        if len(args) < 4:
            raise ValueError("invalid specialization composite projection")
        _record_projection(active, values, args[2], args[3:])
        return  # The remaining operands are literals, types, and result IDs.
    if op == _VECTOR_EXTRACT_DYNAMIC:
        if len(args) != 4:
            raise ValueError("invalid specialization vector projection")
        _record_dynamic_projection(active, values, args[2], args[3])
        return
    uses = values.leaves.keys() & _value_operands(op, args)
    if deferred is not None:
        mentions.discard(deferred)
        uses.discard(deferred)
    active.values.update(uses)
    # Unknown operand roles are possible references, never positive uses.
    active.unknown.update(mentions - uses)


@dataclass
class _ModuleUses:
    values: _SpecializationValues
    memory_budget: int
    local_composites: dict[int, int]
    entries: dict[str, int] = field(default_factory=dict)
    functions: dict[int, _FunctionUses] = field(default_factory=dict)
    unknown: set[int] = field(default_factory=set)
    imports: dict[int, str] = field(default_factory=dict)
    memory: LocalSpecializationMemory | None = None
    active: _FunctionUses | None = None
    opencl: bool = False

    def observe(self, op: int, data: bytes, order: str, start: int, end: int) -> None:
        if op == _ENTRY_POINT:
            if entry := _kernel_entry(data, order, start, end):
                name, function = entry
                if name in self.entries:
                    raise ValueError("duplicate specialization kernel entry")
                self.entries[name] = function
        elif op == _EXT_INST_IMPORT:
            name = _spirv_string(data[start + 4 : end], order)
            result = struct.unpack_from(order + "I", data, start)[0]
            if result in self.imports:
                raise ValueError("duplicate specialization import")
            self.imports[result] = name
        elif op == _MEMORY_MODEL:
            self.opencl = end - start == 8 and struct.unpack_from(
                order + "II", data, start
            ) in ((1, 2), (2, 2))
        elif op == _FUNCTION:
            self._begin_function(data, order, start, end)
        elif op == _FUNCTION_END:
            self._end_function(start, end)
        elif op not in _METADATA and op not in _SCALAR_SPEC_CONSTANTS:
            self._observe_use(
                op, struct.unpack_from(f"{order}{(end - start) // 4}I", data, start)
            )

    def _begin_function(self, data: bytes, order: str, start: int, end: int) -> None:
        if self.active is not None or end - start != 16:
            raise ValueError("invalid specialization function")
        function = struct.unpack_from(order + "I", data, start + 4)[0]
        if function in self.functions:
            raise ValueError("duplicate specialization function")
        self.active = self.functions[function] = _FunctionUses()
        if self.local_composites:
            self.memory = LocalSpecializationMemory(
                self.values.memory_types,
                self.values.integer_literals,
                self.local_composites,
                self.memory_budget,
            )

    def _end_function(self, start: int, end: int) -> None:
        if self.active is None or start != end:
            raise ValueError("invalid specialization function end")
        if self.memory is not None:
            self.active.values.update(_local_storage_values(self.values, self.memory))
            self.memory_budget = self.memory.budget
            self.memory = None
        self.active = None

    def _observe_use(self, op: int, args: tuple[int, ...]) -> None:
        extended = op in (_EXT_INST, _EXT_INST_WITH_FORWARD_REFS)
        import_name = (
            self.imports.get(args[2], "") if extended and len(args) >= 4 else ""
        )
        # Non-semantic sets can refer to constants for debug information.
        if import_name.startswith("NonSemantic."):
            return
        if op == _PHI and len(args) >= 2 and args[1] in self.values.merges:
            return  # The merge's inputs are recorded at its uses.
        mentions = self.values.leaves.keys() & args
        if self.active is None:
            self._observe_global_use(op, args, mentions)
        else:
            _observe_function_use(
                self.active,
                self.values,
                op,
                args,
                import_name,
                extended,
                mentions,
                self.memory,
            )

    def _observe_global_use(
        self, op: int, args: tuple[int, ...], mentions: set[int]
    ) -> None:
        # Composite declarations are tracked by their result and projections by
        # their source and path. Other initializers or lengths can hide uses.
        if op == _SPEC_CONSTANT_OP and _constant_projection(args) is not None:
            return
        if (
            op not in (_CONSTANT_COMPOSITE, _SPEC_CONSTANT_COMPOSITE)
            and op not in _NON_VALUE_GLOBALS
        ):
            self.unknown.update(mentions)
            if self.values.merges:
                self.unknown.update(self.values.merges.keys() & args)


def _module_uses(
    data: bytes, order: str, values: _SpecializationValues
) -> tuple[dict[str, int], dict[int, _FunctionUses], set[int]] | None:
    local_composites = {
        value: type_id
        for value, type_id in values.composite_types.items()
        if value in values.leaves
    }
    uses = _ModuleUses(values, len(data) // 4, local_composites)
    for op, start, end in _instructions(data, order):
        uses.observe(op, data, order, start, end)
    if (
        uses.active is not None
        or not uses.opencl
        or not uses.entries
        or not set(uses.entries.values()) <= uses.functions.keys()
    ):
        return None
    return uses.entries, uses.functions, uses.unknown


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
