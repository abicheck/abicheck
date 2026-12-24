# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Reader for the CTF that GCC and GNU ld write (``gcc -gctf``, libctf).

GNU CTF shares its name and its idea with the illumos format
:mod:`abicheck.ctf_metadata` reads, and nothing else: another magic
(``0xDFF2``), its own header, its own type records, and an archive wrapper that
holds one dictionary of shared types plus one per translation unit whose
definitions conflict. The layout here is binutils' ``include/ctf.h``, format
version 3 (header version byte 4), the only one a released GCC emits.

:func:`parse_gnu_ctf` raises :class:`ValueError` for anything it cannot read in
full. A partial surface would show its missing half as removed types.
"""

from __future__ import annotations

import struct
import zlib
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeVar

from ..model.dwarf_facts import EnumInfo, FieldInfo, StructLayout

_T = TypeVar("_T")

GNU_CTF_MAGIC = 0xDFF2
GNU_CTF_ARCHIVE_MAGIC = 0x8B47F2A4D7623EEB
_VERSION_3 = 4  # CTF_VERSION_3; the byte value is one ahead of the name.

_F_COMPRESS = 0x1
_F_DYNSTR = 0x8  # shared strings are in .dynstr, not .strtab
_HEADER_SIZE = 52
_ARCHIVE_HEADER_SIZE = 40
_LSIZE_SENTINEL = 0xFFFFFFFF
#: From this size on a struct's members use the wide form (``ctf_lmember_t``).
_LARGE_STRUCT = 536870912
_CHILD_BIT = 0x80000000  # a type id local to a per-unit dictionary
_EXTERNAL_BIT = 0x80000000  # a string kept in the ELF string table

_K_INTEGER, _K_FLOAT, _K_POINTER, _K_ARRAY, _K_FUNCTION = 1, 2, 3, 4, 5
_K_STRUCT, _K_UNION, _K_ENUM, _K_FORWARD, _K_TYPEDEF = 6, 7, 8, 9, 10
_K_VOLATILE, _K_CONST, _K_RESTRICT, _K_SLICE = 11, 12, 13, 14
_QUALIFIERS = {_K_VOLATILE: "volatile", _K_CONST: "const", _K_RESTRICT: "restrict"}

#: Bytes of kind-specific data per ``vlen``, and a fixed amount.
_PER_ITEM = {_K_STRUCT: 12, _K_UNION: 12, _K_ENUM: 8, _K_FUNCTION: 4}
_FIXED = {_K_INTEGER: 4, _K_FLOAT: 4, _K_ARRAY: 12, _K_SLICE: 8}


@dataclass
class GnuCtfTypes:
    """The named types of one GNU CTF section, in the checker's DWARF shapes."""

    structs: dict[str, StructLayout] = field(default_factory=dict)
    enums: dict[str, EnumInfo] = field(default_factory=dict)
    typedefs: dict[str, str] = field(default_factory=dict)
    base_types: dict[str, int] = field(default_factory=dict)
    #: Further, different definitions of a name another unit already defined.
    struct_conflicts: dict[str, list[StructLayout]] = field(default_factory=dict)
    enum_conflicts: dict[str, list[EnumInfo]] = field(default_factory=dict)
    type_count: int = 0
    #: Types whose name is in an ELF string table the caller did not supply.
    unnamed_external: int = 0


@dataclass
class _Entry:
    kind: int
    vlen: int
    name_off: int
    size_or_type: int
    extra: bytes


def is_gnu_ctf(data: bytes) -> bool:
    """Whether *data* starts a GNU CTF dictionary or archive, in either byte order."""
    return _byte_order(data) is not None


def _byte_order(data: bytes) -> str | None:
    for order in ("<", ">"):
        if data[:2] == struct.pack(order + "H", GNU_CTF_MAGIC):
            return order
        if data[:8] == struct.pack(order + "Q", GNU_CTF_ARCHIVE_MAGIC):
            return order
    return None


def parse_gnu_ctf(
    data: bytes,
    *,
    dynstr: bytes | None = None,
    strtab: bytes | None = None,
    pointer_size: int = 8,
    max_size: int = 256 * 1024 * 1024,
) -> GnuCtfTypes:
    """Read every named type of a GNU CTF section.

    *dynstr* and *strtab* are the ELF string tables: the linker shares names
    with one of them, so a type named like an exported symbol has its name
    there. *max_size* bounds the decompressed total.
    """
    order = _byte_order(data)
    if order is None:
        raise ValueError(f"not GNU CTF: starts with {data[:8].hex() or 'nothing'}")
    result = GnuCtfTypes()
    parent: _Dictionary | None = None
    budget = max_size
    try:
        for blob in _archive_members(data, order):
            body, budget = _body(blob, order, budget)
            current = _Dictionary(
                blob[:_HEADER_SIZE],
                body,
                order,
                dynstr if blob[3] & _F_DYNSTR else strtab,
                pointer_size,
            )
            if current.is_child:
                current.parent = parent
            elif parent is None:
                # libctf writes the shared dictionary first.
                parent = current
            current.collect(result)
    except struct.error as exc:
        raise ValueError(f"GNU CTF is truncated: {exc}") from exc
    except RecursionError as exc:
        raise ValueError("GNU CTF types refer to each other without end") from exc
    return result


def _archive_members(data: bytes, order: str) -> Iterator[bytes]:
    """Each dictionary of an archive, or *data* itself when it is just one."""
    if data[:2] == struct.pack(order + "H", GNU_CTF_MAGIC):
        yield data
        return
    count, _names, base = struct.unpack_from(order + "3Q", data, 16)
    if _ARCHIVE_HEADER_SIZE + count * 16 > len(data):
        raise ValueError(f"GNU CTF archive lists {count} members past its end")
    for index in range(count):
        _name, offset = struct.unpack_from(
            order + "2Q", data, _ARCHIVE_HEADER_SIZE + index * 16
        )
        start = base + offset + 8
        (size,) = struct.unpack_from(order + "Q", data, base + offset)
        if start + size > len(data):
            raise ValueError(f"GNU CTF archive member {index} runs past its end")
        yield data[start : start + size]


def _body(blob: bytes, order: str, budget: int) -> tuple[bytes, int]:
    """The bytes after the header, decompressed; and what is left of *budget*."""
    magic, version, flags = struct.unpack_from(order + "HBB", blob, 0)
    if magic != GNU_CTF_MAGIC:
        raise ValueError(f"GNU CTF dictionary has magic 0x{magic:04X}")
    if version != _VERSION_3:
        raise ValueError(f"GNU CTF format version byte {version} is not supported")
    if len(blob) < _HEADER_SIZE:
        raise ValueError(f"GNU CTF header is truncated ({len(blob)} bytes)")
    body = blob[_HEADER_SIZE:]
    if flags & _F_COMPRESS:
        try:
            decompressor = zlib.decompressobj()
            body = decompressor.decompress(body, max(budget, 1))
        except zlib.error as exc:
            raise ValueError(f"GNU CTF decompression failed: {exc}") from exc
        if decompressor.unconsumed_tail:
            raise ValueError("GNU CTF decompressed data exceeds the size limit")
    if len(body) > budget:
        raise ValueError("GNU CTF data exceeds the size limit")
    return body, budget - len(body)


class _Dictionary:
    """One CTF dictionary: its types, and names resolved through its parent."""

    def __init__(
        self,
        header: bytes,
        body: bytes,
        order: str,
        external: bytes | None,
        pointer_size: int,
    ) -> None:
        fields = struct.unpack_from(order + "12I", header, 4)
        self.is_child = fields[1] != 0
        type_off, str_off, str_len = fields[9:12]
        if not type_off <= str_off <= str_off + str_len <= len(body):
            raise ValueError("GNU CTF sections run past the end of the data")
        self.parent: _Dictionary | None = None
        self._order = order
        self._strings = body[str_off : str_off + str_len]
        self._external = external
        self._pointer_size = pointer_size
        self._types = [_Entry(0, 0, 0, 0, b""), *self._read(body[type_off:str_off])]
        self._active: set[int] = set()

    def _read(self, data: bytes) -> Iterator[_Entry]:
        pos = 0
        while pos < len(data):
            name, info, size = self._unpack("3I", data, pos)
            pos += 12
            if size == _LSIZE_SENTINEL:
                high, low = self._unpack("2I", data, pos)
                size = (high << 32) | low
                pos += 8
            kind, vlen = info >> 26, info & 0xFFFFFF
            if kind > _K_SLICE:
                raise ValueError(f"GNU CTF type kind {kind} is not known")
            per_item = _PER_ITEM.get(kind, 0)
            if kind in (_K_STRUCT, _K_UNION) and size >= _LARGE_STRUCT:
                per_item = 16
            items = vlen + (vlen & 1) if kind == _K_FUNCTION else vlen
            length = _FIXED.get(kind, 0) + items * per_item
            if pos + length > len(data):
                raise ValueError("GNU CTF type data is truncated")
            yield _Entry(kind, vlen, name, size, data[pos : pos + length])
            pos += length

    def _unpack(self, layout: str, data: bytes, offset: int) -> tuple[int, ...]:
        return struct.unpack_from(self._order + layout, data, offset)

    def _string(self, offset: int) -> str | None:
        """A name; ``None`` when it is in a string table nobody supplied."""
        table = self._strings
        if offset & _EXTERNAL_BIT:
            if self._external is None:
                return None
            table, offset = self._external, offset & ~_EXTERNAL_BIT
        end = table.find(b"\x00", offset)
        if offset >= len(table) or end < 0:
            raise ValueError("GNU CTF name is outside its string table")
        return table[offset:end].decode("utf-8", errors="replace")

    def _entry(self, type_id: int) -> tuple[_Dictionary, _Entry]:
        owner = self
        index = type_id
        if type_id & _CHILD_BIT:
            index = type_id & ~_CHILD_BIT
        elif self.is_child:
            if self.parent is None:
                raise ValueError("GNU CTF dictionary refers to a parent it lacks")
            owner = self.parent
        if index >= len(owner._types):
            raise ValueError(f"GNU CTF type {type_id:#x} does not exist")
        return owner, owner._types[index]

    # -- names and sizes -----------------------------------------------------

    def _type_name(self, type_id: int) -> str:
        owner, entry = self._entry(type_id)
        if entry.kind == 0:
            # Type 0 is what GCC writes for a type CTF cannot express (a vector,
            # a complex number). C's void is a real type, an integer of size 0.
            return "<unrepresented>"
        key = id(entry)
        if key in self._active:
            return "..."
        self._active.add(key)
        try:
            return owner._spelling(entry)
        finally:
            self._active.discard(key)

    def _spelling(self, entry: _Entry) -> str:
        """*entry*, one of this dictionary's types, as the DWARF reader spells it."""
        name = self._string(entry.name_off)
        if name is None:
            name = f"<strtab:{entry.name_off & ~_EXTERNAL_BIT}>"
        kind = entry.kind
        if kind == _K_ENUM or (kind == _K_FORWARD and entry.size_or_type == _K_ENUM):
            return f"enum {name or '<enum>'}"
        if kind in _QUALIFIERS:
            return f"{_QUALIFIERS[kind]} {self._type_name(entry.size_or_type)}"
        if kind == _K_SLICE:
            return self._type_name(self._unpack("I", entry.extra, 0)[0])
        if kind == _K_POINTER:
            target_owner, target = self._entry(entry.size_or_type)
            if target.kind == _K_FUNCTION:
                result, arguments = target_owner._prototype(target)
                return f"{result} (*)({arguments})"
            return f"{self._type_name(entry.size_or_type)} *"
        if kind == _K_FUNCTION:
            result, arguments = self._prototype(entry)
            return f"{result} ({arguments})"
        if kind == _K_ARRAY:
            return self._array_name(entry)
        return name or "<anon>"

    def _array_name(self, entry: _Entry) -> str:
        dimensions: list[str] = []
        while True:
            element, _index, count = self._unpack("3I", entry.extra, 0)
            dimensions.append(f"[{count}]" if count else "[]")
            owner, inner = self._entry(element)
            if inner.kind != _K_ARRAY or owner is not self:
                return self._type_name(element) + "".join(dimensions)
            entry = inner

    def _prototype(self, entry: _Entry) -> tuple[str, str]:
        arguments = self._unpack(f"{entry.vlen}I", entry.extra, 0)
        names = [self._type_name(a) if a else "..." for a in arguments]
        return self._type_name(entry.size_or_type), ", ".join(names) or "void"

    def _size(self, type_id: int, depth: int = 0) -> int | None:
        """``sizeof`` the type; ``None`` when CTF does not state one."""
        if depth > 64:
            return None
        owner, entry = self._entry(type_id)
        kind = entry.kind
        if kind in (_K_INTEGER, _K_FLOAT, _K_STRUCT, _K_UNION, _K_ENUM):
            return entry.size_or_type
        if kind == _K_POINTER:
            return self._pointer_size
        if kind == _K_ARRAY:
            element, _index, count = owner._unpack("3I", entry.extra, 0)
            size = owner._size(element, depth + 1)
            return None if size is None else size * count
        if kind == _K_SLICE:
            return owner._size(owner._unpack("I", entry.extra, 0)[0], depth + 1)
        if kind == _K_TYPEDEF or kind in _QUALIFIERS:
            return owner._size(entry.size_or_type, depth + 1)
        return None

    # -- extraction ----------------------------------------------------------

    def collect(self, result: GnuCtfTypes) -> None:
        """Add this dictionary's named types to *result*."""
        names = self._typedef_names(result)
        for index, entry in enumerate(self._types):
            if entry.kind not in (
                _K_STRUCT,
                _K_UNION,
                _K_ENUM,
                _K_INTEGER,
                _K_FLOAT,
            ):
                continue
            name = self._string(entry.name_off)
            if name is None:
                result.unnamed_external += 1
                continue
            name = name or names.get(index, "")
            if not name:
                continue
            if entry.kind in (_K_INTEGER, _K_FLOAT):
                if entry.size_or_type:  # `void` is an integer of size 0
                    result.base_types.setdefault(name, entry.size_or_type)
            elif entry.kind == _K_ENUM:
                enum = EnumInfo(name, entry.size_or_type, self._enumerators(entry))
                _keep(result.enums, result.enum_conflicts, name, enum)
            else:
                layout = StructLayout(
                    name,
                    entry.size_or_type,
                    fields=list(self._fields(entry, 0, 0)),
                    is_union=entry.kind == _K_UNION,
                )
                _keep(result.structs, result.struct_conflicts, name, layout)
        result.type_count += len(self._types) - 1

    def _typedef_names(self, result: GnuCtfTypes) -> dict[int, str]:
        """Record typedefs; return the name each gives an unnamed local type."""
        names: dict[int, str] = {}
        for entry in self._types:
            if entry.kind != _K_TYPEDEF:
                continue
            name = self._string(entry.name_off)
            if name is None:
                result.unnamed_external += 1
                continue
            result.typedefs.setdefault(name, self._type_name(entry.size_or_type))
            target = entry.size_or_type
            if bool(target & _CHILD_BIT) == self.is_child:
                names.setdefault(target & ~_CHILD_BIT, name)
        return names

    def _enumerators(self, entry: _Entry) -> dict[str, int]:
        members: dict[str, int] = {}
        for index in range(entry.vlen):
            offset, value = self._unpack("Ii", entry.extra, index * 8)
            name = self._string(offset)
            members[f"<strtab:{offset:#x}>" if name is None else name] = value
        return members

    def _fields(self, entry: _Entry, base_bits: int, depth: int) -> Iterator[FieldInfo]:
        if depth > 64:
            raise ValueError("GNU CTF type nests without end")
        wide = entry.size_or_type >= _LARGE_STRUCT
        for index in range(entry.vlen):
            if wide:
                name_off, high, type_id, low = self._unpack(
                    "4I", entry.extra, index * 16
                )
                bits = (high << 32) | low
            else:
                name_off, bits, type_id = self._unpack("3I", entry.extra, index * 12)
            bits += base_bits
            owner, target = self._entry(type_id)
            name = self._string(name_off)
            if name == "" and target.kind in (_K_STRUCT, _K_UNION):
                # An anonymous aggregate's members are the enclosing type's.
                yield from owner._fields(target, bits, depth + 1)
                continue
            width = 0
            if target.kind == _K_SLICE:
                _base, shift, width = owner._unpack("IHH", target.extra, 0)
                bits += shift
            yield FieldInfo(
                name=f"<strtab:{name_off:#x}>" if name is None else name,
                type_name=self._type_name(type_id),
                byte_offset=0 if width else bits // 8,
                byte_size=self._size(type_id),
                bit_offset=bits if width else 0,
                bit_size=width,
            )


def _keep(
    first: dict[str, _T], others: dict[str, list[_T]], name: str, value: _T
) -> None:
    """Keep the first definition of *name*; record a different later one."""
    known = first.setdefault(name, value)
    if known != value and value not in others.get(name, []):
        others.setdefault(name, []).append(value)


def parse_gnu_ctf_section(elf_path: Path, raw: bytes, max_size: int) -> GnuCtfTypes:
    """:func:`parse_gnu_ctf` of *elf_path*'s CTF section, with its string tables."""
    from elftools.elf.elffile import ELFFile

    with open(elf_path, "rb") as f:
        elf = ELFFile(f)  # type: ignore[no-untyped-call]
        tables = [
            bytes(section.data()) if section is not None else None
            for section in map(elf.get_section_by_name, (".dynstr", ".strtab"))
        ]
        pointer_size = elf.elfclass // 8
    return parse_gnu_ctf(
        raw,
        dynstr=tables[0],
        strtab=tables[1],
        pointer_size=pointer_size,
        max_size=max_size,
    )
