# SPDX-License-Identifier: Apache-2.0
"""Read explicit kernel execution requirements from an OpenCL SPIR-V image."""

from __future__ import annotations

import struct

from .sycl_spirv_arguments import _instructions, _kernel_entry, _spirv_order

_MEMORY_MODEL, _ENTRY_POINT, _EXECUTION_MODE = 14, 15, 16
_LITERAL_MODES = {
    35: "subgroup_size",
    5618: "shared_local_memory_size",
    6417: "named_barrier_count",
}


def read_spirv_execution_modes(data: bytes) -> dict[str, dict[str, int | None]] | None:
    """Return explicit literal modes, retaining unknown duplicate values."""
    order = _spirv_order(data)
    if order is None:
        return None
    unpack_pair = struct.Struct(order + "II").unpack_from
    unpack_word = struct.Struct(order + "I").unpack_from
    bound = unpack_word(data, 12)[0]
    kernels: dict[str, int] = {}
    modes: dict[int, dict[str, int | None]] = {}
    opencl = False
    try:
        for opcode, start, end in _instructions(data, order):
            if opcode == _MEMORY_MODEL and end - start == 8:
                addressing, memory = unpack_pair(data, start)
                opencl = addressing in (1, 2) and memory == 2
            elif opcode == _ENTRY_POINT:
                entry = _kernel_entry(data, order, start, end)
                if entry is not None:
                    name, function = entry
                    if name in kernels or not 0 < function < bound:
                        return None
                    kernels[name] = function
            elif opcode == _EXECUTION_MODE:
                if end - start < 8:
                    return None
                function, number = unpack_pair(data, start)
                mode = _LITERAL_MODES.get(number)
                if mode is None:
                    continue
                if not 0 < function < bound:
                    return None
                values = modes.setdefault(function, {})
                value = unpack_word(data, start + 8)[0] if end - start == 12 else None
                if mode == "subgroup_size" and value == 0:
                    value = None
                values[mode] = value if mode not in values else None
    except ValueError:
        return None
    return (
        {name: modes.get(function, {}) for name, function in kernels.items()}
        if opencl
        else None
    )
