# SPDX-License-Identifier: Apache-2.0
"""Verify return-state effects of bounded straight-line AMD64 exports."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from ..model.elf_facts import (
    BENIGN_OSABI,
    ElfMetadata,
    ElfVersionBinding,
    SymbolBinding,
    SymbolType,
)
from ..model.sysv_return_state import ReturnState
from .elf_bulk_entries import symbols_of
from .elf_rdi_load import _ENDBR64, _executable_ranges
from .parse_failures import export_read_failed

log = logging.getLogger(__name__)
_MAX_BODY = 96


@dataclass
class _Machine:
    rsp: int = 0
    rbx_changed: bool = False
    df: bool = False
    mxcsr: int = 0
    x87: int = 0
    # Each cell represents the entry value of its named register XOR a mask,
    # except RBX, where zero/nonzero tracks whether its entry value was lost.
    saved: dict[int, tuple[int, str, int]] = field(default_factory=dict)

    def store(self, offset: int, width: int, register: str, value: int) -> None:
        for prior, (size, _, _) in list(self.saved.items()):
            if prior < offset + width and offset < prior + size:
                del self.saved[prior]
        self.saved[offset] = width, register, value

    def load(self, offset: int, width: int, register: str) -> int | None:
        cell = self.saved.get(offset)
        return cell[2] if cell is not None and cell[:2] == (width, register) else None

    def observe(self, pop_bytes: int) -> ReturnState:
        out = ReturnState(0)
        if self.rbx_changed:
            out |= ReturnState.RBX
        if pop_bytes:
            out |= ReturnState.RSP
        if self.mxcsr & 0xFFC0:
            out |= ReturnState.MXCSR
        if self.x87:
            out |= ReturnState.X87
        if self.df:
            out |= ReturnState.DF
        return out


def _stack_operand(code: bytes, rsp: int, width: int) -> tuple[int, int] | None:
    """Decode only [rsp + disp] with ordinary 64-bit address size."""
    if len(code) < 2 or code[0] & 7 != 4 or code[1] != 0x24:
        return None
    mode = code[0] >> 6
    if mode == 3:
        return None
    size = (0, 1, 4)[mode]
    if len(code) < 2 + size:
        return None
    offset = rsp + int.from_bytes(code[2 : 2 + size], "little", signed=True)
    # Stay within the allocated frame or red zone, below the return address.
    return (offset, 2 + size) if rsp - 128 <= offset and offset + width <= 0 else None


def _control_operation(code: bytes, state: _Machine) -> int | None:
    prefix, register, width, write, read = (
        (2, "mxcsr", 4, 3, 2) if code.startswith(b"\x0f\xae") else (1, "x87", 2, 7, 5)
    )
    if len(code) <= prefix:
        return None
    selector = (code[prefix] >> 3) & 7
    operand = _stack_operand(code[prefix:], state.rsp, width)
    if selector not in (write, read) or operand is None:
        return None
    offset, length = operand
    if selector == write:
        state.store(offset, width, register, getattr(state, register))
    else:
        value = state.load(offset, width, register)
        if value is None:
            return None
        setattr(state, register, value)
    return prefix + length


def _xor_control_word(code: bytes, state: _Machine) -> int | None:
    if len(code) < 6 or (code[2] >> 3) & 7 != 6:
        return None
    operand = _stack_operand(code[2:], state.rsp, 2)
    if operand is None:
        return None
    offset, length = operand
    end = 2 + length + 2
    if len(code) < end or (cell := state.saved.get(offset)) is None:
        return None
    width, register, mask = cell
    value = int.from_bytes(code[end - 2 : end], "little")
    # MXCSR status and rounding bits, and x87 rounding bits, are safe to
    # toggle for any ABI-admissible entry state. Other writes are unknown.
    allowed = {"mxcsr": 0x603F, "x87": 0x0C00}.get(register, 0)
    if value & ~allowed or not allowed:
        return None
    state.store(offset, width, register, mask ^ value)
    return end


def _instruction(code: bytes, state: _Machine) -> int | None:
    if code.startswith(_ENDBR64):
        return len(_ENDBR64)
    if code[0] in (0x90, 0xFC, 0xFD):
        if code[0] != 0x90:
            state.df = code[0] == 0xFD
        return 1
    if code[:2] in (b"\x31\xdb", b"\x33\xdb") or code[:3] in (
        b"\x48\x31\xdb",
        b"\x48\x33\xdb",
    ):
        state.rbx_changed = True
        return 3 if code[0] == 0x48 else 2
    if code[:2] in (b"\x31\xc0", b"\x33\xc0"):
        return 2
    if len(code) >= 5 and code[0] in (0xB8, 0xBB):
        if code[0] == 0xBB:
            state.rbx_changed = True
        return 5
    if code[0] == 0x53:
        state.rsp -= 8
        state.store(state.rsp, 8, "rbx", int(state.rbx_changed))
        return 1
    if code[0] == 0x5B and state.rsp <= -8:
        value = state.load(state.rsp, 8, "rbx")
        if value is None:
            return None
        state.rbx_changed = bool(value)
        state.rsp += 8
        return 1
    if (
        len(code) >= 4
        and code[:2] in (b"\x48\x83", b"\x48\x81")
        and code[2] in (0xC4, 0xEC)
    ):
        end = 4 if code[1] == 0x83 else 7
        if len(code) < end:
            return None
        amount = int.from_bytes(code[3:end], "little", signed=True)
        state.rsp += amount if code[2] == 0xC4 else -amount
        return end
    if code.startswith((b"\x0f\xae", b"\xd9")):
        return _control_operation(code, state)
    if code.startswith(b"\x66\x81"):
        return _xor_control_word(code, state)
    return None


def return_state(code: bytes) -> ReturnState | None:
    """Return the proven violations at RET, or None for an unmodelled body."""
    if len(code) > _MAX_BODY:
        return None
    state = _Machine()
    while code:
        if code[0] in (0xC3, 0xC2):
            if state.rsp != 0 or (code[0] == 0xC2 and len(code) < 3):
                return None
            pop_bytes = 0 if code[0] == 0xC3 else int.from_bytes(code[1:3], "little")
            return state.observe(pop_bytes)
        length = _instruction(code, state)
        if length is None or not -4096 <= state.rsp <= 0:
            return None
        code = code[length:]
    return None


def read_sysv_return_states(
    elf: Any, dynsym: Any, meta: ElfMetadata
) -> dict[str, int] | None:
    if (
        dynsym is None
        or meta.machine != "EM_X86_64"
        or meta.elf_class != 64
        or meta.ei_data != "LSB"
        or meta.osabi not in BENIGN_OSABI
        or meta.is_pie
        or meta.interpreter
        or meta.has_textrel
        or export_read_failed()
    ):
        return None
    pending = {
        name: rows[0].size
        for name, rows in meta.symbol_aliases.items()
        if name
        and len(rows) == 1
        and 0 < rows[0].size <= _MAX_BODY
        and rows[0].sym_type is SymbolType.FUNC
        and rows[0].binding is SymbolBinding.GLOBAL
        and rows[0].version_binding is ElfVersionBinding.UNVERSIONED
        and rows[0].is_default
        and not rows[0].version
    }
    if not pending:
        return None
    try:
        if elf.header.e_type != "ET_DYN":
            return None
        ranges = _executable_ranges(elf)
        states: dict[str, int] = {}
        for sym in symbols_of(dynsym):
            size = pending.pop(sym.name, None)
            if size is None:
                states.pop(sym.name, None)
                continue
            entry = sym.entry
            index = entry.st_shndx
            if (
                not isinstance(index, int)
                or not 0 < index < 0xFF00
                or entry.st_size != size
            ):
                continue
            addr = entry.st_value
            for lo, hi, file_offset in ranges:
                if lo <= addr and addr + size <= hi:
                    elf.stream.seek(file_offset + addr - lo)
                    code = elf.stream.read(size)
                    if len(code) == size and (state := return_state(code)) is not None:
                        states[sym.name] = int(state)
                    break
        return states or None
    except Exception as exc:  # noqa: BLE001 - optional evidence
        log.debug("ELF SysV return state unavailable: %s", exc)
        return None
