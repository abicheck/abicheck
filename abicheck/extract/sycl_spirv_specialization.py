# SPDX-License-Identifier: Apache-2.0
"""Associate scalar specialization IDs with the OpenCL kernels using them."""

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

_SCALAR_SPEC_CONSTANTS = {48: 2, 49: 2, 50: 3}  # True, False, literal
_SPEC_ID = 1
_EXT_INST_IMPORT, _EXT_INST = 11, 12
_CALL, _STORE, _COPY_OBJECT, _LABEL, _RETURN_VALUE = 57, 62, 83, 248, 254
_ENQUEUE_KERNEL = 292
_SCALAR_CONVERSIONS = frozenset(range(109, 117)) | {
    124
}  # ConvertFToU..QuantizeToF16, Bitcast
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
}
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


def _scalar_results(data: bytes, order: str, spec_ids: set[int]) -> dict[int, int]:
    results: dict[int, int] = {}
    scalars: set[int] = set()
    for op, start, end in _instructions(data, order):
        count = (end - start) // 4
        if op == _DECORATE and count == 3:
            result, decoration, spec_id = struct.unpack_from(order + "III", data, start)
            if decoration == _SPEC_ID and spec_id in spec_ids:
                if result in results:
                    return {}
                results[result] = spec_id
        elif op in _SCALAR_SPEC_CONSTANTS and count >= _SCALAR_SPEC_CONSTANTS[op]:
            scalars.add(struct.unpack_from(order + "I", data, start + 4)[0])
        elif op in (_GROUP_DECORATE, _GROUP_MEMBER_DECORATE):
            return {}
    if (
        results.keys() <= scalars
        and len(results) == len(spec_ids)
        and set(results.values()) == spec_ids
    ):
        return results
    return {}


def _value_operands(op: int, args: tuple[int, ...]) -> tuple[int, ...]:
    if op == _STORE:
        return args[1:2]
    if op == _COPY_OBJECT or op in _SCALAR_CONVERSIONS:
        return args[2:3]
    if op == _RETURN_VALUE:
        return args[:1]
    if op == _CALL:
        return args[3:]
    return ()


def _module_uses(
    data: bytes, order: str, ids: set[int]
) -> tuple[dict[str, int], dict[int, _FunctionUses], set[int]] | None:
    entries: dict[str, int] = {}
    functions: dict[int, _FunctionUses] = {}
    unknown: set[int] = set()
    opencl_imports: set[int] = set()
    active: _FunctionUses | None = None
    opencl = False
    for op, start, end in _instructions(data, order):
        if op == _ENTRY_POINT:
            if entry := _kernel_entry(data, order, start, end):
                name, function = entry
                if name in entries:
                    return None
                entries[name] = function
        elif (
            op == _EXT_INST_IMPORT
            and _spirv_string(data[start + 4 : end], order) == "OpenCL.std"
        ):
            opencl_imports.add(struct.unpack_from(order + "I", data, start)[0])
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
        elif op == _FUNCTION_END:
            if active is None or start != end:
                return None
            active = None
        elif op not in _METADATA and op not in _SCALAR_SPEC_CONSTANTS:
            args = struct.unpack_from(f"{order}{(end - start) // 4}I", data, start)
            mentions = ids.intersection(args)
            if active is None:
                # An initializer, length, or composite could carry a use into
                # a kernel without mentioning the scalar result ID there.
                if op not in _NON_VALUE_GLOBALS:
                    unknown.update(mentions)
                continue
            # We only resolve direct calls and the OpenCL standard intrinsics.
            if (
                op == _ENQUEUE_KERNEL
                or op >= 4096
                or (
                    op == _EXT_INST and (len(args) < 4 or args[2] not in opencl_imports)
                )
            ):
                active.opaque = True
            if op == _LABEL:
                active.has_body = True
            if op == _CALL:
                if len(args) < 3:
                    return None
                active.calls.add(args[2])
            uses = ids.intersection(_value_operands(op, args))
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
    """Return proved scalar SpecIds per kernel, with None for ambiguous use."""
    order = _spirv_order(data)
    if order is None or not spec_ids:
        return None
    try:
        results = _scalar_results(data, order, spec_ids)
        if not results or (module := _module_uses(data, order, set(results))) is None:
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
            budget -= len(func.values) + sum(map(len, known))
            if budget < 0:
                return None
            resolved[name] = {results[id_] for id_ in func.values}.union(*known)
        return {name: resolved[function] for name, function in entries.items()}
    except (CycleError, ValueError):
        return None
