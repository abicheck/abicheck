# SPDX-License-Identifier: Apache-2.0
"""Instruction effects for bounded straight-line AMD64 return paths."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..model.sysv_return_state import ReturnState

MAX_BODY = 96
_ENDBR64 = b"\xf3\x0f\x1e\xfa"


@dataclass
class _Machine:
    rsp: int = 0
    changed: ReturnState = ReturnState(0)
    df: bool = False
    mxcsr: int = 0
    x87: int = 0
    # Each cell represents the entry value of its named register XOR a mask,
    # except for GPRs, where zero/nonzero tracks whether its entry value was lost.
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
        out = self.changed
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


# Register numbers are the three encoding bits plus the REX extension.
_GPRS = {
    3: ReturnState.RBX,
    5: ReturnState.RBP,
    12: ReturnState.R12,
    13: ReturnState.R13,
    14: ReturnState.R14,
    15: ReturnState.R15,
}
_GPR_START = {0x31, 0x33, 0x41, 0x45, 0x48, 0x4D, 0x53, 0x55, 0x5B, 0x5D, 0xBB, 0xBD}


def _gpr_instruction(code: bytes, state: _Machine) -> int | None:
    rex = code[0] if 0x40 <= code[0] <= 0x4F else 0
    pos = int(bool(rex))
    if len(code) <= pos:
        return None
    op = code[pos]
    high = (rex & 1) << 3
    if op in (0x31, 0x33):
        # XOR r,r only. Both ModRM fields must extend to the same register.
        if len(code) <= pos + 1 or rex not in (0, 0x48, 0x45, 0x4D):
            return None
        modrm = code[pos + 1]
        low = modrm & 7
        bit = _GPRS.get(high + low)
        if bit is None or modrm != 0xC0 + 9 * low:
            return None
        state.changed |= bit
        return pos + 2
    bit = _GPRS.get(high + (op & 7))
    if bit is None or rex not in (0, 0x41):
        return None
    if 0xB8 <= op <= 0xBF and len(code) >= pos + 5:
        state.changed |= bit
        return pos + 5
    if 0x50 <= op <= 0x57:
        state.rsp -= 8
        state.store(state.rsp, 8, bit.name or "", int(state.changed & bit))
    elif 0x58 <= op <= 0x5F and state.rsp <= -8:
        saved = state.load(state.rsp, 8, bit.name or "")
        if saved is None:
            return None
        state.changed = (state.changed & ~bit) | ReturnState(saved)
        state.rsp += 8
    else:
        return None
    return pos + 1


def _instruction(code: bytes, state: _Machine) -> int | None:
    # Legacy register PXOR and either direction of MOVQ enter MMX mode
    # even for identical operands. No mandatory XMM prefix or memory operand.
    if (
        len(code) >= 3
        and code[0] == 0x0F
        and code[1] in (0x6F, 0x7F, 0xEF)
        and code[2] >= 0xC0
    ):
        state.changed |= ReturnState.MMX
        return 3
    if code.startswith(b"\x0f\x77"):
        state.changed &= ~ReturnState.MMX
        return 2
    if code.startswith(_ENDBR64):
        return len(_ENDBR64)
    if code[0] in (0x90, 0xFC, 0xFD):
        if code[0] != 0x90:
            state.df = code[0] == 0xFD
        return 1
    if code[:2] in (b"\x31\xc0", b"\x33\xc0"):
        return 2
    if len(code) >= 5 and code[0] == 0xB8:
        return 5
    if code[0] in _GPR_START and code[:2] not in (b"\x48\x83", b"\x48\x81"):
        return _gpr_instruction(code, state)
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
    if len(code) > MAX_BODY:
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
