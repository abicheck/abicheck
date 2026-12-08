# SPDX-License-Identifier: Apache-2.0
"""Read direct OpenCL SPIR-V calls to functions with explicit linkage."""

from __future__ import annotations

import struct
from collections import defaultdict
from dataclasses import dataclass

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

_LINKAGE_ATTRIBUTES = 41
_CALL, _LABEL = 57, 248
_EXPORT, _IMPORT, _LINK_ONCE_ODR = 0, 1, 2


@dataclass
class KernelLinkage:
    exports: list[str]
    entries: set[str]
    calls: dict[str, dict[str, list[str]]]


def _reachable_linkage(
    entries: dict[str, int],
    edges: dict[int, set[int]],
    exports: dict[int, str],
    imports: dict[int, str],
    budget: int,
) -> dict[str, dict[str, list[str]]] | None:
    result = {}
    for kernel, function in entries.items():
        visited: set[int] = set()
        stack = [function]
        while stack:
            callee = stack.pop()
            if callee in visited:
                continue
            visited.add(callee)
            targets = edges.get(callee, set())
            budget -= 1 + len(targets)
            if budget < 0:
                return None
            stack.extend(targets)
        defined = sorted({exports[f] for f in visited & exports.keys()})
        required = sorted({imports[f] for f in visited & imports.keys()})
        if defined or required:
            result[kernel] = {"defined": defined, "required": required}
    return result


def read_kernel_linkage(data: bytes) -> KernelLinkage | None:
    """Return image exports and the named functions reached by direct calls."""
    order = _spirv_order(data)
    if order is None:
        return None
    bound = struct.unpack_from(order + "I", data, 12)[0]
    entries: dict[str, int] = {}
    linkage: dict[int, tuple[str, int]] = {}
    functions: set[int] = set()
    bodies: set[int] = set()
    edges: dict[int, set[int]] = defaultdict(set)
    current = None
    opencl = False
    try:
        for op, start, end in _instructions(data, order):
            if op == _ENTRY_POINT:
                if entry := _kernel_entry(data, order, start, end):
                    kernel, function = entry
                    if kernel in entries or not 0 < function < bound:
                        return None
                    entries[kernel] = function
            elif op == _MEMORY_MODEL:
                if (
                    opencl
                    or end - start != 8
                    or struct.unpack_from(order + "II", data, start)
                    not in ((1, 2), (2, 2))
                ):
                    return None
                opencl = True
            elif op == _DECORATE and end - start >= 8:
                target, decoration = struct.unpack_from(order + "II", data, start)
                if decoration != _LINKAGE_ATTRIBUTES:
                    continue
                if not 0 < target < bound or target in linkage or end - start < 16:
                    return None
                name = _spirv_string(data[start + 8 : end - 4], order)
                kind = struct.unpack_from(order + "I", data, end - 4)[0]
                linkage[target] = (name, kind)
            elif op in (_GROUP_DECORATE, _GROUP_MEMBER_DECORATE):
                return None
            elif op == _FUNCTION:
                if current is not None or end - start != 16:
                    return None
                current = struct.unpack_from(order + "I", data, start + 4)[0]
                if not 0 < current < bound or current in functions:
                    return None
                functions.add(current)
            elif op == _LABEL:
                if current is None or end - start != 4:
                    return None
                bodies.add(current)
            elif op == _CALL:
                if current is None or current not in bodies or end - start < 12:
                    return None
                callee = struct.unpack_from(order + "I", data, start + 8)[0]
                if not 0 < callee < bound:
                    return None
                edges[current].add(callee)
            elif op == _FUNCTION_END:
                if current is None or start != end:
                    return None
                current = None
    except ValueError:
        return None
    if not opencl or current is not None or not set(entries.values()) <= bodies:
        return None
    if any(not targets <= functions for targets in edges.values()):
        return None

    exports = {}
    imports = {}
    for fid in linkage.keys() & functions:
        name, kind = linkage[fid]
        if kind == _IMPORT and fid not in bodies:
            imports[fid] = name
        elif kind in (_EXPORT, _LINK_ONCE_ODR) and fid in bodies:
            exports[fid] = name
        else:
            return None
    calls = (
        _reachable_linkage(entries, edges, exports, imports, len(data) // 2)
        if exports or imports
        else {}
    )
    if calls is None:
        return None
    return KernelLinkage(sorted(set(exports.values())), set(entries), calls)
