# SPDX-License-Identifier: Apache-2.0
"""Verify leading updates of exported state on secondary destructor routes."""

from __future__ import annotations

import re
from typing import Any

from elftools.elf.constants import SH_FLAGS

from .elf_bulk_entries import symbols_of
from .elf_rdi_load import _ENDBR64, _executable_ranges
from .elf_verified_vcall import _code_at

_FRAME = bytes.fromhex("55 48 89 e5")
_PREFIX = re.compile(
    rb"\x55\x48\x89\xe5\x48\x83\xec[\x10\x20]\x48\x89\x7d\xf8\xbf(.)\x00\x00\x00\xe8(.{4})",
    re.DOTALL,
)
_GCC = re.compile(
    rb"\x55\x48\x89\xe5\x89\x7d\xfc\x48\x8b\x15(.{4})"
    rb"\x48\x89\xd0\x48\xc1\xe0\x02\x48\x01\xd0\x48\x01\xc0"
    rb"\x48\x89\xc2\x8b\x45\xfc\x48\x01\xd0\x48\x89\x05(.{4})\x90\x5d\xc3",
    re.DOTALL,
)
_CLANG = re.compile(
    rb"\x55\x48\x89\xe5\x89\x7d\xfc\x48\x6b\x05(.{4})\x0a"
    rb"\x8b\x4d\xfc\x48\x01\xc8\x48\x89\x05(.{4})\x5d\xc3",
    re.DOTALL,
)


def _signed(value: bytes) -> int:
    return int.from_bytes(value, "little", signed=True)


def _state_update(code: bytes, start: int) -> int | None:
    body = code.removeprefix(_ENDBR64)
    start += len(code) - len(body)
    match = _GCC.match(body) or _CLANG.match(body)
    if match is None:
        return None
    # RIP addresses the end of the instruction. Clang's multiply also has
    # an immediate byte after the displacement.
    load_end = match.end(1) + int(match.re is _CLANG)
    read_at = start + load_end + _signed(match[1])
    write_at = start + match.end(2) + _signed(match[2])
    return read_at if read_at == write_at else None


class DestructorPrefix:
    """Read only the proven straight-line prefix and its private state helper."""

    def __init__(self, elf: Any, dynsym: Any) -> None:
        self._elf = elf
        self._dynsym = dynsym
        self._ranges = _executable_ranges(elf)
        self._getters: dict[int, set[str]] | None = None

    def _exported_getters(self) -> dict[int, set[str]]:
        getters: dict[int, set[str]] = {}
        writable = [
            (section["sh_addr"], section["sh_addr"] + section["sh_size"])
            for section in self._elf.iter_sections()
            if section["sh_flags"] & SH_FLAGS.SHF_ALLOC
            and section["sh_flags"] & SH_FLAGS.SHF_WRITE
            and not section["sh_flags"] & SH_FLAGS.SHF_TLS
        ]
        for sym in symbols_of(self._dynsym):
            entry = sym.entry
            start, size = entry["st_value"], entry["st_size"]
            if (
                size not in {8, 13, 17}
                or entry["st_info"]["type"] != "STT_FUNC"
                or entry["st_info"]["bind"] != "STB_GLOBAL"
                or entry["st_other"]["visibility"]
                not in {"STV_DEFAULT", "STV_PROTECTED"}
                or entry["st_shndx"] == "SHN_UNDEF"
            ):
                continue
            raw = _code_at(self._elf, start, size, self._ranges)
            code = raw.removeprefix(_ENDBR64)
            tail_size = 1
            if code.startswith(_FRAME):
                if code[-2:] != b"\x5d\xc3":
                    continue
                code = code[4:-2]
                tail_size = 2
            elif code.endswith(b"\xc3"):
                code = code[:-1]
            if len(code) != 7 or code[:3] != b"\x48\x8b\x05":
                continue
            address = start + len(raw) - tail_size + _signed(code[3:])
            if any(lo <= address and address + 8 <= hi for lo, hi in writable):
                getters.setdefault(address, set()).add(sym.name)
        return getters

    def read(self, address: int) -> tuple[str, int] | None:
        first = _code_at(self._elf, address, 26, self._ranges)
        prefix = first.removeprefix(_ENDBR64)
        match = _PREFIX.match(prefix)
        if match is None or not 0 <= match[1][0] <= 9:
            return None
        target = address + len(first) - len(prefix) + match.end() + _signed(match[2])
        effect = _state_update(_code_at(self._elf, target, 50, self._ranges), target)
        if effect is None:
            return None
        if self._getters is None:
            self._getters = self._exported_getters()
        names = self._getters.get(effect, set())
        if len(names) != 1:
            return None
        return next(iter(names)), match[1][0]
