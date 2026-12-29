# SPDX-License-Identifier: Apache-2.0
"""Verify short SysV x86-64 thunk bodies which adjust a receiver and tail-jump."""

from __future__ import annotations

import re
from typing import Any

from ..model.elf_facts import BENIGN_OSABI, ElfMetadata
from .elf_bulk_entries import symbols_of
from .elf_rdi_load import _ENDBR64, _executable_ranges

_THUNK = re.compile(r"_ZTv0_n([0-9]{1,9})_(N.+)")
_NAME = re.compile(r"([1-9][0-9]{0,3})([A-Za-z_][A-Za-z0-9_]*)")
_METHOD = re.compile(r"([1-9][0-9]{0,3})([A-Za-z_][A-Za-z0-9_]*)E.*")


def _lookup(thunk: str) -> tuple[int, str] | None:
    match = _THUNK.fullmatch(thunk)
    return (int(match[1]), "_Z" + match[2]) if match else None


def targets_complete_owner(thunk: str, table: str) -> bool:
    """Require a direct, ordinary member of the complete vtable's simple owner."""
    lookup = _lookup(thunk)
    if lookup is None or not table.startswith("_ZTV"):
        return False
    owner = table[4:]
    enclosing = _NAME.fullmatch(owner)
    target = lookup[1]
    if (
        enclosing is None
        or int(enclosing[1]) != len(enclosing[2])
        or not target.startswith("_ZN" + owner)
    ):
        return False
    terminal = target[3 + len(owner) :]
    if terminal in {"D0Ev", "D1Ev"}:
        return True
    method = _METHOD.fullmatch(terminal)
    return method is not None and int(method[1]) == len(method[2])


def _jump_target(code: bytes, start: int, distance: int) -> int | None:
    body = code.removeprefix(_ENDBR64)
    if body[:6] != b"\x4c\x8b\x17\x49\x03\x7a" or len(body) not in {9, 12}:
        return None
    if int.from_bytes(body[6:7], "little", signed=True) != -distance:
        return None
    if (body[7], len(body)) not in {(0xEB, 9), (0xE9, 12)}:
        return None
    return start + len(code) + int.from_bytes(body[8:], "little", signed=True)


def _body(elf: Any, entry: Any, ranges: list[tuple[int, int, int]]) -> bytes:
    start, size = entry["st_value"], entry["st_size"]
    if size not in {9, 12, 13, 16}:
        return b""
    for lo, hi, offset in ranges:
        if lo <= start and start + size <= hi:
            elf.stream.seek(offset + start - lo)
            return bytes(elf.stream.read(size))
    return b""


def read_verified_virtual_thunks(
    elf: Any, dynsym: Any, metadata: ElfMetadata, candidates: set[str]
) -> set[str]:
    """Require a direct tail jump to the named live export instead of a PLT slot."""
    if (
        not candidates
        or metadata.osabi not in BENIGN_OSABI
        or metadata.has_textrel
        or metadata.is_pie
        or elf.header.e_type != "ET_DYN"
    ):
        return set()
    claims = {name: lookup for name in candidates if (lookup := _lookup(name))}
    wanted = claims.keys() | {target for _, target in claims.values()}
    exports: dict[str, Any] = {}
    for symbol in symbols_of(dynsym):
        if symbol.name not in wanted:
            continue
        entry = symbol.entry
        index = entry["st_shndx"]
        if (
            symbol.name in exports
            or entry["st_info"]["type"] != "STT_FUNC"
            or entry["st_info"]["bind"] != "STB_GLOBAL"
            or not isinstance(index, int)
            or not 0 < index < 0xFF00
            or not entry["st_size"]
        ):
            exports[symbol.name] = None
        else:
            exports[symbol.name] = entry
    ranges = _executable_ranges(elf)
    result = set()
    for name, (distance, target) in claims.items():
        thunk = exports.get(name)
        method = exports.get(target)
        if thunk is None or method is None:
            continue
        destination = method["st_value"]
        if not any(lo <= destination < hi for lo, hi, _ in ranges):
            continue
        if (
            _jump_target(_body(elf, thunk, ranges), thunk["st_value"], distance)
            == destination
        ):
            result.add(name)
    return result
