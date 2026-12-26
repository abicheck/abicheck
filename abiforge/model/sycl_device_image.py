# SPDX-License-Identifier: Apache-2.0
"""Write a SYCL library's device side without a SYCL compiler.

:class:`Device` states what a library registers with the SYCL runtime. ``c_source``
writes it as DPC++ does: one payload for each target, its registration
descriptor, its kernel names and its property sets. A plain C compiler builds the
result. The SDK lane of ``run/sycl_device_cells.py`` reads the same :class:`Device`
back from what DPC++ builds, so the written library stands for the real one.

Nothing here can run: the payloads carry interfaces and no code.
"""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass, field

import zstandard

#: A native argument that the compiler removed.
UNREAD = "unread"
#: The scope of a device global: ``shared`` lives in an allocation that every
#: image uses, ``image`` in the image itself.
SCOPES = ("shared", "image")


@dataclass(frozen=True)
class Constant:
    """A specialization constant: ``(width, offset)`` of each member."""

    members: tuple[tuple[int, int], ...]
    size: int
    default: bytes


@dataclass(frozen=True)
class Device:
    #: Kernel name to its native arguments, the removed ones included.
    kernels: dict[str, tuple[str, ...]]
    aspects: tuple[int, ...] = ()
    work_group: tuple[int, ...] = ()
    sub_group: int = 0
    constants: dict[str, Constant] = field(default_factory=dict)
    #: Name to ``(type, byte size, scope)``.
    globals: dict[str, tuple[str, int, str]] = field(default_factory=dict)
    #: Symbol to ``(result, parameters)``.
    functions: dict[str, tuple[str, tuple[str, ...]]] = field(default_factory=dict)
    targets: tuple[str, ...] = ("spir64",)
    compressed: bool = False


class _Spirv:
    """The interface of one module: types, entry points, imports and exports."""

    def __init__(self) -> None:
        self._next = 1
        self._types: dict[tuple[object, ...], int] = {}
        self.names: list[bytes] = []
        self.decorations: list[bytes] = []
        self.declarations: list[bytes] = []
        self.functions: list[bytes] = []
        self.modes: list[bytes] = []

    def new(self) -> int:
        self._next += 1
        return self._next - 1

    @staticmethod
    def _op(code: int, *operands: int) -> bytes:
        return struct.pack(
            f"<{len(operands) + 1}I", ((len(operands) + 1) << 16) | code, *operands
        )

    @staticmethod
    def _text(text: str) -> tuple[int, ...]:
        raw = text.encode() + b"\0"
        raw += b"\0" * (-len(raw) % 4)
        return struct.unpack(f"<{len(raw) // 4}I", raw)

    def _declare(self, key: tuple[object, ...], code: int, *operands: int) -> int:
        if key not in self._types:
            self._types[key] = self.new()
            self.declarations.append(self._op(code, self._types[key], *operands))
        return self._types[key]

    def type(self, name: str) -> int:
        """The type of an argument, a member or a global."""
        if name == "void":
            return self._declare((name,), 19)
        if name in ("i8", "i32", "i64"):
            return self._declare((name,), 21, int(name[1:]), 0)
        if name == "f32":
            return self._declare((name,), 22, 32)
        if name == "i32x4":
            return self._declare((name,), 28, self.type("i32"), self._four())
        if name == "ptr":  # an argument of a device function
            return self.pointer(8, "i32")
        return self.struct(*{"record": ("i32", "i32"), "offset": ("i64",)}[name])

    def _four(self) -> int:
        key = ("constant", 4)
        if key not in self._types:
            of = self.type("i32")
            self._types[key] = self.new()
            self.declarations.append(self._op(43, of, self._types[key], 4))
        return self._types[key]

    def struct(self, *members: str) -> int:
        return self._declare(
            ("struct", *members), 30, *(self.type(member) for member in members)
        )

    def pointer(self, storage: int, name: str | int) -> int:
        to = self.type(name) if isinstance(name, str) else name
        return self._declare(("pointer", storage, to), 32, storage, to)

    def _argument(self, shape: str) -> tuple[int, bool]:
        """A kernel argument's type, and whether it is passed by value."""
        if shape in ("global", "local"):
            return self.pointer(5 if shape == "global" else 4, "i32"), False
        if shape in ("record", "offset"):
            return self.pointer(7, shape), True
        return self.type(shape), False

    def _export(self, target: int, name: str) -> None:
        self.decorations.append(self._op(71, target, 41, *self._text(name), 0))

    def function(self, result: str, parameters: list[tuple[int, bool]]) -> int:
        returned = self.type(result)
        kind = self._declare(
            ("function", returned, *(p for p, _ in parameters)),
            33,
            returned,
            *(p for p, _ in parameters),
        )
        function = self.new()
        body = self._op(54, returned, function, 0, kind)
        for type_id, by_value in parameters:
            argument = self.new()
            body += self._op(55, type_id, argument)
            if by_value:
                self.decorations.append(self._op(71, argument, 38, 2))
        body += self._op(248, self.new())
        body += self._op(253) if result == "void" else self._op(255)
        self.functions.append(body + self._op(56))
        return function

    def kernel(self, name: str, arguments: tuple[str, ...], sub_group: int) -> None:
        live = [self._argument(shape) for shape in arguments if shape != UNREAD]
        function = self.function("void", live)
        self.names.append(self._op(15, 6, function, *self._text(name)))
        if sub_group:
            self.modes.append(self._op(16, function, 35, sub_group))

    def export(self, name: str, result: str, parameters: tuple[str, ...]) -> None:
        listed = [(self.type(p), False) for p in parameters]
        self._export(self.function(result, listed), name)

    def variable(self, name: str, kind: str, scope: str) -> None:
        if scope == "shared":
            holder = self._declare(
                ("shared", kind), 30, self.pointer(5, "i8"), self.type(kind)
            )
        else:
            holder = self.struct(kind)
        pointer = self.pointer(5, holder)
        variable = self.new()
        self.declarations.append(self._op(59, pointer, variable, 5))
        self._export(variable, name)

    def words(self) -> bytes:
        capabilities = b"".join(self._op(17, c) for c in (4, 5, 6, 11, 38, 58, 19))
        return b"".join(
            (
                struct.pack("<5I", 0x07230203, 0x10400, 0, self._next, 0),
                capabilities,
                self._op(14, 2, 2),
                *self.names,
                *self.modes,
                *self.decorations,
                *self.declarations,
                *self.functions,
            )
        )


def spirv(device: Device) -> bytes:
    module = _Spirv()
    for name, arguments in device.kernels.items():
        module.kernel(name, arguments, device.sub_group)
    for symbol, (result, parameters) in device.functions.items():
        module.export(symbol, result, parameters)
    for name, (kind, _size, scope) in device.globals.items():
        module.variable(name, kind, scope)
    return module.words()


def _elf(
    machine: int,
    sections: list[tuple[str, int, bytes]],
    *,
    kind: int = 2,
    ident: bytes = b"",
    flags: int = 0,
) -> bytes:
    """An ELF64 file that holds only *sections*: ``(name, type, content)``."""
    names = b"\0" + b"".join(n.encode() + b"\0" for n, _, _ in sections) + b".names\0"
    listed = [*sections, (".names", 3, names)]
    at = 64 + 64 * (len(listed) + 1)
    headers, data = bytes(64), b""
    for name, section_type, content in listed:
        headers += struct.pack(
            "<IIQQQQIIQQ",
            names.index(name.encode() + b"\0"),
            section_type,
            0,
            0,
            at + len(data),
            len(content),
            0,
            0,
            1,
            0,
        )
        data += content
    header = struct.pack(
        "<16sHHIQQQIHHHHHH",
        (b"\x7fELF\x02\x01" + ident).ljust(16, b"\0"),
        kind,
        machine,
        1,
        0,
        0,
        64,
        flags,
        64,
        0,
        0,
        64,
        len(listed) + 1,
        len(listed),
    )
    return header + headers + data


def _gpu_image() -> bytes:
    """An Intel GPU image for one product, as its compatibility note names it."""
    note = struct.pack("<3I8sI", 8, 4, 6, b"IntelGT\0", 0x030F0007)
    return _elf(205, [(".note.intelgt.compat", 7, note)])


def _cuda_image() -> bytes:
    """A CUDA fatbinary with one native image for ``sm_90a``."""
    code = _elf(
        190, [(".nv.info", 0x70000000, b"")], ident=b"\1\x41\x08", flags=90 << 8
    )
    record = bytearray(64)
    struct.pack_into("<HHIQ", record, 0, 2, 0x101, len(record), len(code))
    struct.pack_into("<I", record, 28, 90)
    struct.pack_into("<I", record, 40, 1 << 20)
    size = len(record) + len(code)
    return struct.pack("<IHHQ", 0xBA55ED50, 1, 16, size) + bytes(record) + code


def payload(device: Device, target: str) -> bytes:
    if target == "spir64":
        data = spirv(device)
    elif target == "spir64_x86_64":
        data = _elf(62, [], kind=0xFF04)
    else:
        data = _gpu_image() if target == "spir64_gen" else _cuda_image()
    return zstandard.compress(data) if device.compressed else data


_BYTES, _NUMBER = 2, 1


def _mask(arguments: tuple[str, ...]) -> bytes:
    bits = sum(1 << i for i, shape in enumerate(arguments) if shape == UNREAD)
    return struct.pack("<Q", len(arguments)) + bits.to_bytes(
        (len(arguments) + 7) // 8, "little"
    )


def _sized(data: bytes) -> bytes:
    """A byte array starts with its length in bits."""
    return struct.pack("<Q", 8 * len(data)) + data


def _words(*values: int) -> bytes:
    return struct.pack(f"<{len(values)}I", *values)


def property_sets(device: Device) -> dict[str, dict[str, bytes | int]]:
    """The property sets of each image: bytes, or a number."""
    requirements: dict[str, bytes | int] = {"aspects": _sized(_words(*device.aspects))}
    if device.work_group:
        padded = (*device.work_group, 1, 1)[:3]
        requirements["reqd_work_group_size_uint64_t"] = _sized(
            struct.pack("<3Q", *padded)
        )
        requirements["work_group_num_dim"] = len(device.work_group)
    if device.sub_group:
        requirements["reqd_sub_group_size"] = device.sub_group
    constants: dict[str, bytes | int] = {}
    next_id = 0
    for name, constant in device.constants.items():
        members = b""
        end = 0
        for width, offset in constant.members:
            members += _words(next_id, offset, width)
            next_id += 1
            end = offset + width
        if end < constant.size:  # the padding after the last member
            members += _words(0xFFFFFFFF, end, constant.size - end)
        constants[name] = _sized(members)
    defaults = b"".join(constant.default for constant in device.constants.values())
    sets: dict[str, dict[str, bytes | int]] = {
        "SYCL/kernel param opt": {
            name: _mask(arguments) for name, arguments in device.kernels.items()
        },
        "SYCL/device requirements": requirements,
        "SYCL/specialization constants": constants,
        "SYCL/specialization constants default values": (
            {"all": _sized(defaults)} if constants else {}
        ),
        "SYCL/exported symbols": {
            **dict.fromkeys(device.functions, 1),
            **{name: 1 for name, g in device.globals.items() if g[2] == "shared"},
        },
        "SYCL/device globals": {
            f"_Z{len(name)}{name}": _sized(_words(size, SCOPES.index(scope)))
            for name, (_kind, size, scope) in device.globals.items()
        },
    }
    return {name: items for name, items in sets.items() if items}


def _array(name: str, data: bytes, extra: str = "") -> str:
    return (
        f"static const unsigned char {name}[]{extra} = "
        f"{{{','.join(map(str, data)) or '0'}}};"
    )


_TYPES = """#pragma pack(push, 8)
struct sy_prop { const char *name; const void *value; unsigned type; unsigned long long size; };
struct sy_set { const char *name; const struct sy_prop *begin, *end; };
struct sy_entry { const void *address; const char *name; unsigned long size; int flags, reserved; };
struct sy_image {
  unsigned short version; unsigned char kind, format;
  const char *target, *compile, *link;
  const unsigned char *begin, *end;
  const struct sy_entry *entries, *entries_end;
  const struct sy_set *sets, *sets_end;
};
"""


def c_source(device: Device) -> str:
    """The registration data and payloads of *device*, as C."""
    lines = [_TYPES]
    names = sorted({*device.kernels, *device.functions})
    lines.append(
        "static const struct sy_entry sy_entries[] = {"
        + ",".join(f"{{0, {json.dumps(name)}, 0, 0, 0}}" for name in names)
        + "};"
    )
    table = []
    for i, (set_name, items) in enumerate(property_sets(device).items()):
        rows = []
        for j, (name, value) in enumerate(items.items()):
            key = json.dumps(name)
            if isinstance(value, int):
                rows.append(f"{{{key}, 0, {_NUMBER}, {value}}}")
            else:
                lines.append(_array(f"sy_v{i}_{j}", value))
                rows.append(f"{{{key}, sy_v{i}_{j}, {_BYTES}, {len(value)}}}")
        lines.append(f"static const struct sy_prop sy_p{i}[] = {{{','.join(rows)}}};")
        table.append(f"{{{json.dumps(set_name)}, sy_p{i}, sy_p{i} + {len(items)}}}")
    for i, target in enumerate(device.targets):
        attributes = (
            f' __asm__(".sycl_offloading.{i}.data") __attribute__((used, section('
            f'"__CLANG_OFFLOAD_BUNDLE__sycl-{target}"), aligned(16)))'
        )
        lines += [
            _array(f"sy_payload{i}", payload(device, target), attributes),
            f"static const struct sy_set sy_sets{i}[] = {{{','.join(table)}}};",
            f"__attribute__((used)) static const struct sy_image sy_image{i} = {{",
            f'  3, 4, 0, {json.dumps(target)}, "", "",',
            f"  sy_payload{i}, sy_payload{i} + sizeof sy_payload{i},",
            f"  sy_entries, sy_entries + {len(names)},",
            f"  sy_sets{i}, sy_sets{i} + {len(table)},",
            "};",
        ]
    lines += ["#pragma pack(pop)"]
    return "\n".join(lines) + "\n"
