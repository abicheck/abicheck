# SPDX-License-Identifier: Apache-2.0
"""Verify narrow SysV x86-64 thunk bodies that adjust a virtual receiver."""

from __future__ import annotations

import re
from typing import Any

from elftools.common.exceptions import ELFError
from elftools.elf.dynamic import DynamicSegment

from ..model.covariant_vbase import covariant_vbase_lookup
from ..model.elf_facts import BENIGN_OSABI, ElfMetadata
from .elf_bulk_entries import symbols_of
from .elf_rdi_load import _ENDBR64, _executable_ranges

_THUNK = re.compile(r"_ZTv0_n([0-9]{1,9})_(N.+)")
_FIXED_THUNK = re.compile(r"_ZThn([0-9]{1,9})_(N.+)")
_COVARIANT_THUNK = re.compile(r"_ZTcv0_n([0-9]{1,9})_v0_n[0-9]{1,9}_(N.+)")
_RESULT_FRAME = bytes.fromhex("55 48 89 e5 48 83 ec 10 48 89 7d f8")
_FORWARD_THIS = bytes.fromhex("48 8b 45 f8 48 89 c7 e8")
_FORWARD_THIS_AND_BOOL = bytes.fromhex(
    "89 f0 88 45 f4 0f b6 55 f4 48 8b 45 f8 89 d6 48 89 c7 e8"
)
_NAME = re.compile(r"([1-9][0-9]{0,3})([A-Za-z_][A-Za-z0-9_]*)")
_CLANG_FRAME = bytes.fromhex("55 48 89 e5 48 89 7d f8 48 8b 7d f8")
_RETURN_GUARD = bytes.fromhex("48 85 c0 75 07 b8 00 00 00 00 eb 10")
_RETURN_READ = bytes.fromhex("48 89 c2 48 8b 12 48 83 ea")
_RETURN_ADD = bytes.fromhex("48 8b 12 48 01 d0 c9 c3")
_CLANG_COVARIANT_RECEIVER = bytes.fromhex(
    "55 48 89 e5 48 83 ec 20 40 88 f0 48 89 7d f8 24 01 88 45 f7 "
    "48 8b 7d f8 48 8b 07 48 03 78"
)
_CLANG_COVARIANT_CALL = bytes.fromhex("8a 45 f7 24 01 0f b6 f0 e8")
_CLANG_COVARIANT_RESULT = bytes.fromhex(
    "48 89 45 e8 48 83 f8 00 74 11 48 8b 45 e8 48 8b 08 48 03 41"
)
_CLANG_COVARIANT_TAIL = bytes.fromhex(
    "48 89 45 e0 eb 08 31 c0 48 89 45 e0 eb 00 48 8b 45 e0 48 83 c4 20 5d c3"
)
_METHOD = re.compile(r"([1-9][0-9]{0,3})([A-Za-z_][A-Za-z0-9_]*)E.*")


def _lookup(thunk: str) -> tuple[int, str] | None:
    match = (
        _THUNK.fullmatch(thunk)
        or _COVARIANT_THUNK.fullmatch(thunk)
        or _FIXED_THUNK.fullmatch(thunk)
    )
    return (int(match[1]), "_Z" + match[2]) if match else None


def targets_complete_owner(thunk: str, table: str) -> bool:
    """Require a direct, ordinary member of the complete vtable's simple owner."""
    lookup = _lookup(thunk)
    if lookup is None or not table.startswith("_ZTV"):
        return False
    return is_simple_owned_method(lookup[1], table[4:])


def is_simple_owned_method(target: str, owner: str) -> bool:
    """Match a method of a simple Itanium class without inheriting a name prefix."""
    enclosing = _NAME.fullmatch(owner)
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
    if body.startswith(_CLANG_FRAME):
        start_of_load = len(_CLANG_FRAME)
        end_of_adjustment = start_of_load + 11
        instructions = body[start_of_load:end_of_adjustment]
        if (
            instructions[:6] != b"\x48\x8b\x07\x48\x8b\x40"
            or instructions[7:] != b"\x48\x01\xc7\x5d"
        ):
            return None
        immediate, jump = instructions[6:7], body[end_of_adjustment:]
    elif body.startswith(b"\x4c\x8b\x17\x49\x03\x7a"):
        immediate, jump = body[6:7], body[7:]
    else:
        return None
    if int.from_bytes(immediate, "little", signed=True) != -distance:
        return None
    if len(jump) not in {2, 5} or (jump[0], len(jump)) not in {(0xEB, 2), (0xE9, 5)}:
        return None
    return start + len(code) + int.from_bytes(jump[1:], "little", signed=True)


def _fixed_jump(code: bytes, start: int, distance: int) -> int | None:
    body = code.removeprefix(_ENDBR64)
    if (
        body.startswith(b"\x48\x83\xef")
        and len(body) >= 4
        and body[3] == distance < 128
    ):
        jump = body[4:]
    elif body.startswith(_CLANG_FRAME + b"\x48\x83\xc7") and len(body) >= 16:
        point = len(_CLANG_FRAME) + 3
        if (
            int.from_bytes(body[point : point + 1], "little", signed=True) != -distance
            or body[point + 1 : point + 2] != b"\x5d"
        ):
            return None
        jump = body[point + 2 :]
    else:
        return None
    if len(jump) not in {2, 5} or (jump[0], len(jump)) not in {(0xEB, 2), (0xE9, 5)}:
        return None
    return start + len(code) + int.from_bytes(jump[1:], "little", signed=True)


def _code_at(
    elf: Any, start: int, size: int, ranges: list[tuple[int, int, int]]
) -> bytes:
    for lo, hi, offset in ranges:
        if lo <= start and start + size <= hi:
            elf.stream.seek(offset + start - lo)
            return bytes(elf.stream.read(size))
    return b""


def _body(elf: Any, start: int, size: int, ranges: list[tuple[int, int, int]]) -> bytes:
    if size not in {9, 12, 13, 16, 25, 28, 29, 32, 89, 93}:
        return b""
    return _code_at(elf, start, size, ranges)


def _inline_covariant_call(
    code: bytes, start: int, receiver_distance: int
) -> tuple[int, int] | None:
    """Check the frame, null branch and both signed offsets of an inline thunk."""
    body = code.removeprefix(_ENDBR64)
    if not body.startswith(_CLANG_COVARIANT_RECEIVER):
        return None
    first = len(_CLANG_COVARIANT_RECEIVER)
    receiver = int.from_bytes(body[first : first + 1], "little", signed=True)
    if receiver != -receiver_distance or not body[first + 1 :].startswith(
        _CLANG_COVARIANT_CALL
    ):
        return None
    call = first + 1 + len(_CLANG_COVARIANT_CALL)
    returned = body[call + 4 :]
    if not returned.startswith(_CLANG_COVARIANT_RESULT):
        return None
    result = len(_CLANG_COVARIANT_RESULT)
    if returned[result + 1 :] != _CLANG_COVARIANT_TAIL:
        return None
    offset = int.from_bytes(returned[result : result + 1], "little", signed=True)
    end = start + len(code) - len(body) + call + 4
    target = end + int.from_bytes(body[call : call + 4], "little", signed=True)
    return target, -offset


def _result_wrapper_call(
    elf: Any, address: int, ranges: list[tuple[int, int, int]]
) -> tuple[int, int | None] | None:
    """Verify the wrapper's receiver forwarding and, when present, result adjustment."""
    code = _code_at(elf, address, 72, ranges)
    prefix = code[:4] if code.startswith(_ENDBR64) else b""
    body = code[len(prefix) :]
    if not body.startswith(_RESULT_FRAME):
        return None
    rest = body[len(_RESULT_FRAME) :]
    for call in (_FORWARD_THIS, _FORWARD_THIS_AND_BOOL):
        if not rest.startswith(call) or len(rest) < len(call) + 4:
            continue
        end = len(prefix) + len(_RESULT_FRAME) + len(call) + 4
        displacement = int.from_bytes(
            rest[len(call) : len(call) + 4], "little", signed=True
        )
        tail = code[end:]
        base = len(_RETURN_GUARD) + len(_RETURN_READ)
        result_distance = None
        if tail.startswith(_RETURN_GUARD + _RETURN_READ) and tail[
            base + 1 :
        ].startswith(_RETURN_ADD):
            result_distance = int.from_bytes(
                tail[base : base + 1], "little", signed=True
            )
        return address + end + displacement, result_distance
    return None


def _plt_slot(elf: Any, address: int, ranges: list[tuple[int, int, int]]) -> int | None:
    code = _code_at(elf, address, 10, ranges)
    jump = code.removeprefix(_ENDBR64)
    if len(jump) < 6 or not jump.startswith(b"\xff\x25"):
        return None
    return (
        address
        + len(code)
        - len(jump)
        + 6
        + int.from_bytes(jump[2:6], "little", signed=True)
    )


def _plt_targets(elf: Any, dynsym: Any, slots: set[int]) -> dict[int, str]:
    if not slots:
        return {}
    segments = [
        segment
        for segment in elf.iter_segments()
        if isinstance(segment, DynamicSegment)
    ]
    if len(segments) != 1:
        return {}
    segment = segments[0]
    strings = dynsym.stringtable
    if segment.get_table_offset("DT_SYMTAB") != (
        dynsym["sh_addr"],
        dynsym["sh_offset"],
    ) or segment.get_table_offset("DT_STRTAB") != (
        strings["sh_addr"],
        strings["sh_offset"],
    ):
        return {}
    try:
        table = segment.get_relocation_tables().get("JMPREL")
    except (ELFError, OSError, ValueError, StopIteration):
        return {}
    if table is None or not table.is_RELA() or table.num_relocations() > 2**20:
        return {}
    result: dict[int, str] = {}
    seen: set[int] = set()
    for entry in table.iter_relocations():
        slot = entry["r_offset"]
        if slot not in slots:
            continue
        if slot in seen or entry["r_info_type"] != 7 or entry["r_addend"] != 0:
            result.pop(slot, None)
        elif 0 < entry["r_info_sym"] < dynsym.num_symbols():
            # R_X86_64_JUMP_SLOT: the dynamic loader resolves this named function.
            result[slot] = str(dynsym.get_symbol(entry["r_info_sym"]).name)
        seen.add(slot)
    return result


def read_verified_virtual_thunks(
    elf: Any,
    dynsym: Any,
    metadata: ElfMetadata,
    candidates: set[str],
    local_thunks: dict[tuple[int, str], int],
) -> tuple[set[tuple[int | None, str]], set[tuple[int | None, str]]]:
    """Verify a tail jump to the named export, directly or through its PLT relocation."""
    if (
        (not candidates and not local_thunks)
        or metadata.osabi not in BENIGN_OSABI
        or metadata.has_textrel
        or metadata.is_pie
        or elf.header.e_type != "ET_DYN"
    ):
        return set(), set()
    claims = {
        candidate: lookup
        for candidate in [(None, name) for name in candidates] + list(local_thunks)
        if (lookup := _lookup(candidate[1]))
    }
    wanted = candidates | {target for _, target in claims.values()}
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
    result: set[tuple[int | None, str]] = set()
    verified_wrapper: set[tuple[int | None, str]] = set()
    indirect: dict[tuple[int | None, str], tuple[int, str]] = {}
    for reference, (distance, target) in claims.items():
        local_address, name = reference
        method = exports.get(target)
        if method is None:
            continue
        if local_address is None:
            entry = exports.get(name)
            if entry is None:
                continue
            start, size = entry["st_value"], entry["st_size"]
        else:
            start, size = local_address, local_thunks[local_address, name]
        destination = method["st_value"]
        if not any(lo <= destination < hi for lo, hi, _ in ranges):
            continue
        code = _body(elf, start, size, ranges)
        jump = (
            _fixed_jump(_code_at(elf, start, size, ranges), start, distance)
            if name.startswith("_ZTh") and 0 < size <= 32
            else _jump_target(code, start, distance)
        )
        if name.startswith("_ZTc"):
            wrapper = (
                _result_wrapper_call(elf, jump, ranges)
                if jump is not None
                else _inline_covariant_call(code, start, distance)
            )
            if wrapper is None:
                continue
            jump, result_distance = wrapper
            return_lookup = covariant_vbase_lookup(name)
            if return_lookup == (target, result_distance):
                verified_wrapper.update((reference, (start, name)))
        if jump == destination:
            result.add(reference)
            result.add((start, name))
        elif jump is not None and (slot := _plt_slot(elf, jump, ranges)) is not None:
            indirect[reference] = (slot, target)
            indirect[start, name] = (slot, target)
    try:
        relocations = _plt_targets(elf, dynsym, {slot for slot, _ in indirect.values()})
    except (ELFError, OSError, ValueError, OverflowError):
        return result, result & verified_wrapper
    result.update(
        reference
        for reference, (slot, target) in indirect.items()
        if relocations.get(slot) == target
    )
    return result, result & verified_wrapper
