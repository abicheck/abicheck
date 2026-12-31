# SPDX-License-Identifier: Apache-2.0
"""Conservative decoding boundaries for SysV return-state evidence."""

import pytest

from abicheck.extract.sysv_return_instructions import return_state
from abicheck.model.sysv_return_state import ReturnState


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("c3 fd", ReturnState(0)),  # Bytes after RET are unreachable.
        ("b8 fd 00 00 00 c3", ReturnState(0)),  # STD byte inside a MOV immediate.
        ("f3 0f 1e fa 53 31 db 5b c3", ReturnState(0)),
        ("fd fc c2 00 00", ReturnState(0)),
        ("31 db fd c2 08 00", ReturnState.RBX | ReturnState.DF | ReturnState.RSP),
        ("0f ae 5c 24 f8 66 81 74 24 f8 20 00 0f ae 54 24 f8 c3", ReturnState(0)),
        ("0f ae 5c 24 f8 66 81 74 24 f8 00 40 0f ae 54 24 f8 c3", ReturnState.MXCSR),
        ("d9 7c 24 fc 66 81 74 24 fc 00 08 d9 6c 24 fc c3", ReturnState.X87),
        ("eb 01 fd c3", None),  # Unsupported flow cannot certify either side.
        ("e8 00 00 00 00 fd c3", None),
        ("c2 08", None),
        ("53 c3", None),  # The address consumed by RET is not the entry return address.
        (
            "0f ae 14 24 c3",
            None,
        ),  # No saved control word and would access the return slot.
        ("0f ae 5c 24 f8 66 81 74 24 f8 00 80 0f ae 54 24 f8 c3", None),
        ("0f ae 5c 24 f8 d9 7c 24 fa 0f ae 54 24 f8 c3", None),
    ],
)
def test_sysv_return_state_decode(body: str, expected: ReturnState | None) -> None:
    assert return_state(bytes.fromhex(body)) == expected


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("41", None),  # REX without opcode.
        ("41 57 41 5f c3", ReturnState(0)),
        ("41 5f c3", None),  # Would consume the return address.
        ("41 90 c3", None),  # XCHG with an untracked register.
        ("45 31 c0 c3", None),  # R8 is caller-saved.
        ("41 31 e4 c3", None),  # REX.B alone does not extend the source.
        ("4d 31 ec c3", None),
        ("41 54 41 5d c3", None),
        ("41 bf 01 00 00 c3", None),
        ("41 bf 01 00 00 00 c3", ReturnState.R15),
        ("45 33 f6 fd c3", ReturnState.R14 | ReturnState.DF),
        ("31 ed 55 31 ed 5d c3", ReturnState.RBP),
        ("41 54 53 45 31 e4 31 db 5b 41 5c c3", ReturnState(0)),
    ],
)
def test_gpr_encoding_boundaries(body: str, expected: ReturnState | None) -> None:
    assert return_state(bytes.fromhex(body)) == expected


@pytest.mark.parametrize("saved_count", [1, 64])
@pytest.mark.parametrize("joint", [False, True])
def test_joint_return_masks(saved_count: int, joint: bool) -> None:
    pushes = ("53", "55", "4154", "4155", "4156", "4157")
    zeroes = ("4831db", "4831ed", "4d31e4", "4d31ed", "4d31f6", "4d31ff")
    pops = ("5b", "5d", "415c", "415d", "415e", "415f")
    suffixes = [
        bytes.fromhex(
            ("0f ae 5c 24 f8 66 81 74 24 f8 00 20 0f ae 54 24 f8 " if c & 4 else "")
            + ("d9 7c 24 f8 66 81 74 24 f8 00 04 d9 6c 24 f8 " if c & 8 else "")
            + ("fd " if c & 16 else "")
            + ("c2 08 00" if c & 2 else "c3")
        )
        for c in range(0, 32 if joint else 1, 2)
    ]
    for saved in range(saved_count):
        frame = [i for i in range(6) if saved >> i & 1]
        for written in range(64):
            body = "".join(pushes[i] for i in frame)
            body += "".join(z for i, z in enumerate(zeroes) if written >> i & 1)
            body += "".join(pops[i] for i in reversed(frame))
            prefix = bytes.fromhex(body)
            lost = written & ~saved
            for index, suffix in enumerate(suffixes):
                expected = (lost & 1) | ((lost >> 1) << 5) | (index << 1)
                assert return_state(prefix + suffix) == expected


def test_mmx_requires_emms_after_the_last_register_operation():
    emms = bytes.fromhex("0f 77")
    ret = b"\xc3"
    for modrm in range(0xC0, 0x100):
        pxor = bytes((0x0F, 0xEF, modrm))
        assert return_state(pxor + ret) == 1024
        assert return_state(pxor + emms + ret) == 0
        assert return_state(emms + pxor + ret) == 1024
        assert return_state(pxor + emms + pxor + ret) == 1024
        assert return_state(pxor + b"\xfd" + ret) == 1040
    # A memory source, an SSE prefix and 3DNow! FEMMS are outside this grammar.
    for body in ("0f ef 00 c3", "66 0f ef c0 c3", "0f 0e c3", "0f ef"):
        assert return_state(bytes.fromhex(body)) is None


def test_mmx_control_transitions_and_envelope():
    # Each prefix establishes one of the four reachable DF/MMX states.
    # All 196 instruction encodings must preserve the unrelated coordinate.
    operations = [
        (b"\x90", 0, 0),
        (b"\xfd", 16, 16),
        (b"\xfc", 16, 0),
        (b"\x0f\x77", 1024, 0),
    ]
    for opcode in (0x6F, 0x7F, 0xEF):
        head = bytes([0x0F, opcode])
        assert return_state(head) is None
        for modrm in range(192):
            assert return_state(head + bytes([modrm, 0xC3])) is None
        for modrm in range(192, 256):
            code = head + bytes([modrm])
            # XMM encodings have a mandatory prefix, no MMX mode transition.
            for prefix in (b"\x66", b"\xf3"):
                assert return_state(prefix + code + b"\xc3") is None
            operations.append((code, 1024, 1024))
    assert len(operations) == 196
    for state in (0, 16, 1024, 1040):
        prefix = (b"\xfd" if state & 16 else b"") + (
            b"\x0f\xef\xc0" if state & 1024 else b""
        )
        for op, writes, value in operations:
            code = prefix + op + b"\xc3"
            expected = (state & ~writes) | value
            assert return_state(code) == expected
            assert return_state(code + b"\xfd\x0f\xef\xc0") == expected
            padded = code.rjust(96, b"\x90")
            assert return_state(padded) == expected
            assert return_state(b"\x90" + padded) is None
