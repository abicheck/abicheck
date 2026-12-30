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
