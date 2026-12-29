# SPDX-License-Identifier: Apache-2.0
"""Clang C++ vector arguments and returns under function-local AVX features."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from typing import Literal

from abiforge.model.sysv_cxx_wide_vector import MODES, Mode

Target = Literal["no-avx", "avx"]
TARGETS: tuple[Target, ...] = ("no-avx", "avx")
WITNESS = "cxx-wide-vector-local-target-return"
ARGUMENT_WITNESS = "cxx-wide-vector-local-target-argument"
LAST_PAIR_WITNESS = "cxx-wide-vector-local-target-last-xmm-pair"
PARTIAL_STACK_WITNESS = "cxx-wide-vector-local-target-partial-stack"
SRET_ROLLBACK_WITNESS = "cxx-wide-vector-local-target-sret-rollback"
PAIR_WITNESS = "cxx-wide-vector-local-target-two-arguments"
MIXED_ROLLBACK_WITNESS = "cxx-wide-vector-local-target-mixed-rollback"
TRANSITIONS = tuple(product(MODES, TARGETS, TARGETS))


@dataclass(frozen=True, slots=True)
class Prefix:
    doubles: int
    integers: int = 0
    sret: bool = False
    pair: bool = False

    @property
    def symbol(self) -> str:
        if self.pair:
            return f"consume_pair{self.doubles}"
        if self.sret:
            return "consume_sret5"
        if self.integers:
            return f"consume_mixed{self.integers}"
        return f"consume{self.doubles}" if self.doubles else "consume"

    @property
    def argument_index(self) -> int:
        return self.doubles + self.integers + bool(self.integers) + 1

    @property
    def sse_slots(self) -> int:
        return self.doubles + (self.integers == 5 and not self.sret)


PREFIXES = (
    Prefix(0),
    Prefix(6),
    Prefix(7),
    Prefix(8),
    Prefix(7, 5),
    Prefix(7, 6),
    Prefix(7, 5, sret=True),
    *(Prefix(n, pair=True) for n in (0, 6, 7, 8)),
)


def case_name(mode: Mode, old: Target, new: Target) -> str:
    return f"{mode}-{old}-to-{new}"


def carrier(mode: Mode, target: Target) -> str:
    if mode == "base":
        return "sret"
    return "ymm0" if target == "avx" else "xmm0+xmm1"


def argument_carrier(mode: Mode, target: Target, prefix: Prefix) -> str:
    slot = prefix.sse_slots
    if prefix.pair:
        if mode == "base" or slot == 8:
            return "stack/stack+32"
        if target == "avx":
            return f"ymm{slot}/" + ("stack" if slot == 7 else f"ymm{slot + 1}")
        if slot == 7:
            return "xmm7+stack/stack+32"
        if slot == 6:
            return "xmm6+xmm7/split-stack"
        return "xmm0+xmm1/xmm2+xmm3"
    if mode == "base" or slot == 8:
        return "stack"
    if target == "avx":
        return f"ymm{slot}"
    if slot == 7:
        return "xmm7+stack"
    return f"xmm{slot}+xmm{slot + 1}"


def representative(mode: Mode, old: Target, new: Target) -> tuple[Mode, Target, Target]:
    if mode == "base":
        return "base", "no-avx", "no-avx"
    return "avx", old, new


REPRESENTATIVES = tuple(dict.fromkeys(representative(*p) for p in TRANSITIONS))
