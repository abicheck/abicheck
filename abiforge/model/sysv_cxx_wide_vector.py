# SPDX-License-Identifier: Apache-2.0
"""Clang SysV wide-vector argument and result classes in C++ records."""

from __future__ import annotations

from itertools import product
from typing import Literal

Mode = Literal["base", "avx", "avx2"]
MODES: tuple[Mode, ...] = ("base", "avx", "avx2")
OPTIONS: dict[Mode, tuple[str, ...]] = {
    "base": ("-mno-avx",),
    "avx": ("-mavx",),
    "avx2": ("-mavx2",),
}
WITNESSES = (
    "cxx-wide-vector-target-argument",
    "cxx-wide-vector-target-return",
    "cxx-wide-vector-sse-pressure",
    "cxx-wide-vector-mixed-bank-rollback",
)

TRANSITIONS = tuple(product(MODES, repeat=2))


def case_name(old: Mode, new: Mode) -> str:
    return f"{old}-to-{new}"


def representative(old: Mode, new: Mode) -> tuple[Mode, Mode]:
    return "avx" if old == "avx2" else old, "avx" if new == "avx2" else new


def broken(old: Mode, new: Mode) -> bool:
    return (old == "base") != (new == "base")


REPRESENTATIVES = tuple(dict.fromkeys(representative(*pair) for pair in TRANSITIONS))
