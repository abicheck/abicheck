# SPDX-License-Identifier: Apache-2.0
"""Operand evidence must anchor a carrier or thunk before reporting a break."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from elftools.dwarf.locationlists import BaseAddressEntry, LocationEntry, LocationExpr

from abicheck.extract.dwarf_sysv_entry_carrier import _entry_register
from abicheck.extract.elf_verified_vcall import (
    _fixed_jump,
    _inline_covariant_call,
    _jump_target,
)


class Unit(dict[str, int]):
    def get_top_DIE(self) -> SimpleNamespace:
        return SimpleNamespace(
            attributes={"DW_AT_low_pc": SimpleNamespace(value=0x100)}
        )


class Location:
    def __init__(self, parsed: Any, *, valid: bool = True) -> None:
        self.parsed = parsed
        self.valid = valid

    def attribute_has_location(self, *_: Any) -> bool:
        return self.valid

    def parse_from_attribute(self, *_: Any, **__: Any) -> Any:
        return self.parsed


@pytest.mark.parametrize(
    ("attributes", "parser", "expected"),
    [
        ({}, Location(LocationExpr([0x55])), None),
        (
            {"DW_AT_location": "loc", "DW_AT_start_scope": 4},
            Location(LocationExpr([0x55])),
            None,
        ),
        ({"DW_AT_location": "loc"}, Location(LocationExpr([0x55]), valid=False), None),
        ({"DW_AT_location": "loc"}, Location(LocationExpr([])), None),
        ({"DW_AT_location": "loc"}, Location(LocationExpr([0x61, 0x93, 8])), None),
        ({"DW_AT_location": "loc"}, Location(LocationExpr([0x61, 0x93, 4])), "xmm0"),
        ({"DW_AT_location": "loc"}, Location(LocationExpr([0x56])), None),
        (
            {"DW_AT_location": "loc"},
            Location([LocationEntry(0, 0, -1, -1, [0x55], True)]),
            None,
        ),
        (
            {"DW_AT_location": "loc"},
            Location([LocationEntry(0, 0, 1, 9, [0x55], False)]),
            None,
        ),
        (
            {"DW_AT_location": "loc"},
            Location(
                [
                    BaseAddressEntry(0, 0, 0x80),
                    LocationEntry(0, 0, 0x80, 0x82, [0x55], False),
                ]
            ),
            "rdi",
        ),
        (
            {"DW_AT_location": "loc"},
            Location(
                [
                    LocationEntry(0, 0, 0x100, 0x110, [0x55], True),
                    LocationEntry(0, 0, 0, 1, [0x61], False),
                ]
            ),
            None,
        ),
    ],
)
def test_only_an_unambiguous_register_at_the_machine_entry_is_evidence(
    attributes: dict[str, Any], parser: Location, expected: str | None
) -> None:
    assert (
        _entry_register(
            Unit(version=5), SimpleNamespace(attributes=attributes), 0x100, 4, parser
        )
        == expected
    )


@pytest.mark.parametrize(
    ("instructions", "distance", "expected"),
    [
        ("48 83 ef 08 eb 10", 8, 0x116),
        ("48 83 ef 08", 8, None),
        ("48 83 ef 08 74 10", 8, None),
        ("48 83 ef 08 eb 10", 16, None),
        ("55 48 89 e5 48 89 7d f8 48 8b 7d f8 48 83 c7 f8 5d e9 01 00 00 00", 8, 0x117),
        ("55 48 89 e5 48 89 7d f8 48 8b 7d f8 48 83 c7 f8 90 e9 01 00 00 00", 8, None),
    ],
)
def test_fixed_thunk_must_adjust_the_receiver_and_transfer_control(
    instructions: str, distance: int, expected: int | None
) -> None:
    assert _fixed_jump(bytes.fromhex(instructions), 0x100, distance) == expected


@pytest.mark.parametrize(
    ("instructions", "distance", "expected"),
    [
        ("4c 8b 17 49 03 7a e8 eb 08", 24, 0x111),
        ("4c 8b 17 49 03 7a e8 eb 08", 16, None),
        ("4c 8b 17 49 03 7a e8 74 08", 24, None),
        ("4c 8b 17 49 03 7a e8 c3", 24, None),
        (
            "55 48 89 e5 48 89 7d f8 48 8b 7d f8 48 8b 07 48 8b 40 e8 48 01 c7 5d e9 00 00 00 00",
            24,
            0x11C,
        ),
        (
            "55 48 89 e5 48 89 7d f8 48 8b 7d f8 48 8b 07 48 8b 40 e8 48 01 c0 5d e9 00 00 00 00",
            24,
            None,
        ),
    ],
)
def test_virtual_thunk_must_lookup_the_receiver_word_and_jump(
    instructions: str, distance: int, expected: int | None
) -> None:
    assert _jump_target(bytes.fromhex(instructions), 0x100, distance) == expected


@pytest.mark.parametrize("offset", [0, 26, 29, 51, 75])
def test_covariant_thunk_proof_requires_the_null_guard_and_both_adjustments(
    offset: int,
) -> None:
    # Clang's frame, signed receiver lookup, direct call, guarded result
    # lookup, and return. Each change invalidates one part of that evidence.
    code = bytes.fromhex(
        "55 48 89 e5 48 83 ec 20 40 88 f0 48 89 7d f8 24 01 88 45 f7 "
        "48 8b 7d f8 48 8b 07 48 03 78 e8 "
        "8a 45 f7 24 01 0f b6 f0 e8 00 00 00 00 "
        "48 89 45 e8 48 83 f8 00 74 11 48 8b 45 e8 48 8b 08 48 03 41 e0 "
        "48 89 45 e0 eb 08 31 c0 48 89 45 e0 eb 00 48 8b 45 e0 48 83 c4 20 5d c3"
    )
    assert _inline_covariant_call(code, 0x100, 24) == (0x12C, 32)
    modified = code[:offset] + b"\x90" + code[offset + 1 :]
    assert _inline_covariant_call(modified, 0x100, 24) is None
