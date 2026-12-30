# SPDX-License-Identifier: Apache-2.0
"""SysV vector argument placement after Clang splits wide IR vectors."""

from __future__ import annotations

import pytest

from abicheck.compare.vector_registers import (
    _legalized_vector_arguments,
    _RegisterUse,
)


@pytest.mark.parametrize(
    ("register_width", "occupied", "vectors", "expected"),
    [
        (16, 4, ((64, True),), ("four 128-bit vector registers",)),
        (16, 5, ((64, True),), ("three 128-bit vector registers and stack",)),
        (16, 6, ((64, True),), ("two 128-bit vector registers and stack",)),
        (16, 7, ((64, True),), ("128-bit vector register and stack",)),
        (16, 8, ((64, True),), ("stack in split vector slots",)),
        (32, 6, ((64, True),), ("pair of 256-bit vector registers",)),
        (32, 7, ((64, True),), ("256-bit vector register and stack",)),
        (64, 7, ((64, True),), ("512-bit vector register",)),
        (16, 6, ((32, True),), ("pair of 128-bit vector registers",)),
        (16, 7, ((32, True),), ("128-bit vector register and stack",)),
        (32, 7, ((32, True),), ("256-bit vector register",)),
        (
            32,
            6,
            ((64, True), (32, True)),
            ("pair of 256-bit vector registers", "stack in split vector slots"),
        ),
        (
            32,
            6,
            ((64, False), (32, True)),
            ("stack", "256-bit vector register"),
        ),
        (
            16,
            4,
            ((32, True), (64, True)),
            (
                "pair of 128-bit vector registers",
                "two 128-bit vector registers and stack",
            ),
        ),
    ],
)
def test_vector_legalization_respects_remaining_registers(
    register_width: int,
    occupied: int,
    vectors: tuple[tuple[int, bool], ...],
    expected: tuple[str, ...],
) -> None:
    prefix = tuple((_RegisterUse(sse=1), True) for _ in range(occupied))
    # A preceding argument already classified as byval leaves all registers free.
    prefix += ((_RegisterUse(sse=1), False),)
    placed = prefix + tuple(
        (_RegisterUse(sse=1, wide_bytes=width), direct) for width, direct in vectors
    )
    assert (
        _legalized_vector_arguments(
            tuple(width for width, _ in vectors), placed, register_width
        )
        == expected
    )
