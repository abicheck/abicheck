# SPDX-License-Identifier: Apache-2.0
"""Read the argument ABI of OpenCL kernel entry points from a SPIR-V image.

The SPIR-V grammar supplies the opcodes and decoration enumerants. Result IDs,
debug names and instructions in the function body do not describe the ABI.
An unhandled argument type leaves that kernel's signature unknown.
"""

from __future__ import annotations

import struct
from collections.abc import Callable, Iterator

MAX_SPIRV_IMAGE_BYTES = 64 << 20
_MAGIC = {b"\x03\x02\x23\x07": "<", b"\x07\x23\x02\x03": ">"}
_MEMORY_MODEL, _ENTRY_POINT = 14, 15
_VOID, _BOOL, _INT, _FLOAT, _VECTOR = 19, 20, 21, 22, 23
_IMAGE, _SAMPLER = 25, 26
_ARRAY, _STRUCT, _POINTER, _FUNCTION_TYPE = 28, 30, 32, 33
_FORWARD_POINTER, _CONSTANT = 39, 43
_FUNCTION, _PARAMETER, _FUNCTION_END = 54, 55, 56
_DECORATE, _MEMBER_DECORATE = 71, 72
_GROUP_DECORATE, _GROUP_MEMBER_DECORATE = 74, 75
_ARRAY_STRIDE, _PACKED, _OFFSET, _PARAM_ATTR, _ALIGNMENT = 6, 10, 35, 38, 44
_BY_VALUE = 2
_PARAMETER_EXTENSION = {0: "zeroext", 1: "signext"}
_TYPES = {
    _VOID,
    _BOOL,
    _INT,
    _FLOAT,
    _VECTOR,
    _IMAGE,
    _SAMPLER,
    _ARRAY,
    _STRUCT,
    _POINTER,
    _FUNCTION_TYPE,
}
_IMAGE_TYPES = {
    (0, 0): "image1d_t",
    (0, 1): "image1d_array_t",
    (1, 0): "image2d_t",
    (1, 1): "image2d_array_t",
    (2, 0): "image3d_t",
    (5, 0): "image1d_buffer_t",
}
_IMAGE_ACCESS = {0: "read_only", 1: "write_only", 2: "read_write"}


class _Module:
    def __init__(
        self, *, typed_pointers: bool = False, parameter_extensions: bool = False
    ) -> None:
        self.typed_pointers = typed_pointers
        self.address_bits = 0
        self.entries: dict[str, int | None] = {}
        self.entry_ids: set[int] = set()
        self.types: dict[int, tuple[int, tuple[int, ...]]] = {}
        self.constants: dict[int, tuple[int, ...]] = {}
        self.functions: dict[int, tuple[int, int, list[tuple[int, int]]]] = {}
        self._completed: set[int] = set()
        self.decorations: dict[tuple[int, int], int] = {}
        self.by_value_parameters: set[int] = set()
        self.parameter_extensions: dict[int, set[int]] | None = (
            {} if parameter_extensions else None
        )
        self.member_offsets: dict[tuple[int, int], int] = {}
        self._shapes: dict[tuple[int, int], str | None] = {}
        self._recursive_shapes: dict[tuple[int, int], str | None] = {}
        self._forward_pointers: dict[int, int | None] = {}
        self._guarded_pointers: set[int] | None = None
        self._parameters: list[tuple[int, int]] | None = None
        self._active: int | None = None

    def instruction(self, op: int, args: tuple[int, ...]) -> None:
        if op == _MEMORY_MODEL and len(args) == 2 and args[1] == 2:  # OpenCL
            self.address_bits = {1: 32, 2: 64}.get(args[0], 0)
        elif op in _TYPES and args:
            self.types[args[0]] = op, args[1:]
        elif op == _FORWARD_POINTER and self.typed_pointers and len(args) == 2:
            pointer, storage = args
            self._forward_pointers[pointer] = (
                None if pointer in self._forward_pointers else storage
            )
        elif op == _CONSTANT and len(args) in (3, 4):
            self.constants[args[1]] = (args[0], *args[2:])
        elif op in (_FUNCTION, _PARAMETER, _FUNCTION_END):
            self._observe_function(op, args)
        elif op == _DECORATE:
            self._decorate(args)
        elif op == _MEMBER_DECORATE and len(args) == 4 and args[2] == _OFFSET:
            self.member_offsets[args[0], args[1]] = args[3]

    def _observe_function(self, op: int, args: tuple[int, ...]) -> None:
        if op == _FUNCTION:
            self._parameters = None
            self._active = None
            if len(args) == 4 and args[1] in self.entry_ids:
                self._active = args[1]
                self._completed.discard(args[1])
                self._parameters = []
                self.functions[args[1]] = args[0], args[3], self._parameters
        elif op == _PARAMETER:
            if len(args) == 2 and self._parameters is not None:
                self._parameters.append((args[0], args[1]))
        else:
            if not args and self._active is not None:
                self._completed.add(self._active)
            self._active = None
            self._parameters = None

    def _decorate(self, args: tuple[int, ...]) -> None:
        if len(args) == 3:
            target, kind, value = args
            if kind == _PARAM_ATTR:
                if value == _BY_VALUE:
                    self.by_value_parameters.add(target)
                elif (
                    self.parameter_extensions is not None
                    and value in _PARAMETER_EXTENSION
                ):
                    self.parameter_extensions.setdefault(target, set()).add(value)
            else:
                self.decorations[target, kind] = value
        elif len(args) == 2 and args[1] == _PACKED:
            self.decorations[args[0], _PACKED] = 1

    def entry(self, name: str, function: int) -> None:
        self.entries[name] = None if name in self.entries else function
        self.entry_ids.add(function)

    def signature(self, function: int | None) -> list[str] | None:
        if function is None or function not in self._completed:
            return None
        result, func_type, params = self.functions[function]
        if (
            len(params) > 256
            or self.types.get(result) != (_VOID, ())
            or self.types.get(func_type)
            != (_FUNCTION_TYPE, (result, *(type_id for type_id, _ in params)))
        ):
            return None
        signature = []
        for type_id, param_id in params:
            shape = self.parameter_signature(type_id, param_id)
            if shape is None:
                return None
            signature.append(shape)
        return signature

    def parameter_signature(self, type_id: int, param_id: int) -> str | None:
        extensions = (self.parameter_extensions or {}).get(param_id)
        if extensions:
            kind, _ = self.types.get(type_id, (0, ()))
            shape = self._parameter_shape(type_id)
            if (
                kind not in (_INT, _BOOL)
                or len(extensions) != 1
                or shape is None
                or param_id in self.by_value_parameters
            ):
                return None
            return f"{shape} {_PARAMETER_EXTENSION[next(iter(extensions))]}"
        if param_id not in self.by_value_parameters:
            return self._parameter_shape(type_id)
        kind, pointee = self.types.get(type_id, (0, ()))
        if kind != _POINTER or len(pointee) != 2:
            return None
        shape = self.shape(pointee[1])
        if shape is None:
            return None
        align = self.decorations.get((param_id, _ALIGNMENT))
        return f"byval({shape})" + (f" align={align}" if align else "")

    def _parameter_shape(self, type_id: int) -> str | None:
        kind, args = self.types.get(type_id, (0, ()))
        if kind == _SAMPLER:
            return "sampler_t" if not args else None
        if kind != _IMAGE:
            return self.shape(type_id)
        if len(args) != 8:
            return None
        sampled_type, dimension, depth, arrayed, multisampled, sampled, fmt, access = (
            args
        )
        # OpenCL's core image handles use a void sampled type and an unknown
        # format. Leave depth, multisampling and other image types unreadable.
        if self.types.get(sampled_type) != (_VOID, ()) or any(
            (depth, multisampled, sampled, fmt)
        ):
            return None
        image = _IMAGE_TYPES.get((dimension, arrayed))
        qualifier = _IMAGE_ACCESS.get(access)
        return f"{image}[{qualifier}]" if image and qualifier else None

    def shape(self, type_id: int, depth: int = 24) -> str | None:
        result = self._tree_shape(type_id, depth)
        if result is not None or not self._forward_pointers:
            return result
        key = (type_id, depth)
        if key not in self._recursive_shapes:
            self._recursive_shapes[key] = self._recursive_shape(type_id, depth)
        return self._recursive_shapes[key]

    def _tree_shape(self, type_id: int, depth: int) -> str | None:
        if not depth:
            return None
        key = (type_id, depth)
        if key not in self._shapes:
            self._shapes[key] = self._shape(type_id, depth - 1, self._tree_shape)
        return self._shapes[key]

    def _validated_forward_pointers(self) -> set[int]:
        if self._guarded_pointers is not None:
            return self._guarded_pointers
        guarded_pointers = set()
        for pointer, storage in self._forward_pointers.items():
            op, operands = self.types.get(pointer, (0, ()))
            if op == _POINTER and len(operands) == 2 and operands[0] == storage:
                pointee_op, _ = self.types.get(operands[1], (0, ()))
                if pointee_op == _STRUCT:
                    guarded_pointers.add(pointer)
        self._guarded_pointers = guarded_pointers
        return guarded_pointers

    def _recursive_shape(self, type_id: int, depth: int) -> str | None:
        guarded_pointers = self._validated_forward_pointers()
        if not guarded_pointers:
            return None

        # Back-references are relative to the active type path. Two images
        # can assign unrelated SPIR-V result IDs to the same recursive type.
        path: dict[int, int] = {}
        budget = 4096

        def render(current: int, remaining: int) -> str | None:
            nonlocal budget
            budget -= 1
            if remaining <= 0 or budget < 0:
                return None
            if current in path:
                start = path[current]
                if any(
                    index >= start and ancestor in guarded_pointers
                    for ancestor, index in path.items()
                ):
                    return f"ref[-{len(path) - start}]"
                return None
            path[current] = len(path)
            shape = self._shape(current, remaining - 1, render)
            del path[current]
            return shape

        return render(type_id, depth)

    def _shape(
        self, type_id: int, depth: int, render: Callable[[int, int], str | None]
    ) -> str | None:
        kind, args = self.types.get(type_id, (0, ()))
        if kind == _VOID and not args and self.typed_pointers:
            return "void"
        if kind == _BOOL and not args:
            return "bool"
        if kind == _INT and len(args) == 2 and 0 < args[0] <= 128:
            return f"i{args[0]}"
        if kind == _FLOAT and len(args) == 1 and args[0] in (16, 32, 64):
            return f"f{args[0]}"
        if kind == _POINTER and len(args) == 2:
            # Kernel argument packing only needs the pointer representation.
            address = f"ptr{self.address_bits}[{args[0]}]"
            if not self.typed_pointers:
                return address
            pointee = render(args[1], depth)
            if pointee is not None and self.address_bits:
                return f"{address}<{pointee}>"
            return None
        if kind in (_ARRAY, _VECTOR) and len(args) == 2:
            base = render(args[0], depth)
            length = self._array_length(args[1]) if kind == _ARRAY else args[1]
            if base is None or not length:
                return None
            stride = self.decorations.get((type_id, _ARRAY_STRIDE))
            if kind == _ARRAY:
                return f"{base}[{length}]" + (f" stride={stride}" if stride else "")
            return f"vec{length}<{base}>"
        if kind == _STRUCT and len(args) <= 128:
            return self._record_shape(type_id, args, depth, render)
        return None

    def _record_shape(
        self,
        type_id: int,
        members: tuple[int, ...],
        depth: int,
        render: Callable[[int, int], str | None],
    ) -> str | None:
        fields = []
        size = 0
        for index, member in enumerate(members):
            field = render(member, depth)
            if field is None:
                return None
            offset = self.member_offsets.get((type_id, index))
            fields.append(f"{field}@{offset}" if offset is not None else field)
            size += len(fields[-1]) + 2
            if size > 4096:
                return None
        prefix = "packed" if (type_id, _PACKED) in self.decorations else ""
        return prefix + "{" + ", ".join(fields) + "}"

    def _array_length(self, result_id: int) -> int | None:
        value = self.constants.get(result_id)
        if value is None:
            return None
        kind, args = self.types.get(value[0], (0, ()))
        if kind != _INT or len(args) != 2:
            return None
        if args[0] in (8, 16, 32) and len(value) == 2:
            return value[1]
        if args[0] == 64 and len(value) == 3:
            return value[1] | (value[2] << 32)
        return None


def _spirv_order(data: bytes) -> str | None:
    order = _MAGIC.get(data[:4])
    if order is None or len(data) % 4 or not 20 <= len(data) <= MAX_SPIRV_IMAGE_BYTES:
        return None
    version, _, bound, schema = struct.unpack_from(order + "4I", data, 4)
    return order if version >> 16 == 1 and bound and not schema else None


def _instructions(data: bytes, order: str) -> Iterator[tuple[int, int, int]]:
    """Yield the opcode and the byte bounds of its operands."""
    at = 20
    word = struct.Struct(order + "I")
    while at < len(data):
        (opcode,) = word.unpack_from(data, at)
        words, op = opcode >> 16, opcode & 0xFFFF
        end = at + words * 4
        if not words or end > len(data):
            raise ValueError("invalid SPIR-V instruction length")
        yield op, at + 4, end
        at = end


def _spirv_string(data: bytes, order: str) -> str:
    # SPIR-V strings are words in module byte order, then bytes in increasing
    # significance within each word.
    if order == ">":
        data = b"".join(data[i : i + 4][::-1] for i in range(0, len(data), 4))
    name, nul, _rest = data.partition(b"\0")
    if not nul or not name or any(not 32 <= c < 127 for c in name):
        raise ValueError("invalid SPIR-V string")
    return name.decode("ascii")


def _kernel_entry(
    data: bytes, order: str, start: int, end: int
) -> tuple[str, int] | None:
    if end - start < 12:
        raise ValueError("invalid SPIR-V entry point")
    model, function = struct.unpack_from(order + "II", data, start)
    if model != 6:  # Kernel
        return None
    return _spirv_string(data[start + 8 : end], order), function


def read_kernel_arguments(data: bytes) -> dict[str, list[str] | None] | None:
    """Return kernel argument shapes, or None for an unreadable/other image."""
    order = _spirv_order(data)
    if order is None:
        return None
    module = _Module()
    try:
        for op, start, end in _instructions(data, order):
            if op == _ENTRY_POINT:
                if entry := _kernel_entry(data, order, start, end):
                    module.entry(*entry)
            elif op in (_GROUP_DECORATE, _GROUP_MEMBER_DECORATE):
                # Indirect decorations could carry layout or by-value attributes.
                return None
            elif op in _TYPES or op in (
                _MEMORY_MODEL,
                _CONSTANT,
                _FUNCTION,
                _PARAMETER,
                _FUNCTION_END,
                _DECORATE,
                _MEMBER_DECORATE,
            ):
                module.instruction(
                    op, struct.unpack_from(f"{order}{(end - start) // 4}I", data, start)
                )
    except ValueError:
        return None
    if not module.address_bits:
        return None
    return {
        name: module.signature(function) for name, function in module.entries.items()
    }
