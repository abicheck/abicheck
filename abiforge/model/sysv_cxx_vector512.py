# SPDX-License-Identifier: Apache-2.0
"""Bounded Clang SysV placement of one v16f32 wrapper."""

from itertools import product
from typing import Literal, NamedTuple

Mode = Literal["base", "avx", "avx512f"]
Target = Literal["xmm", "ymm", "zmm"]
MODES: tuple[Mode, ...] = ("base", "avx", "avx512f")
TARGETS: tuple[Target, ...] = ("xmm", "ymm", "zmm")
OPTIONS: dict[Mode, tuple[str, ...]] = {
    "base": ("-mno-avx",),
    "avx": ("-mavx",),
    "avx512f": ("-mavx512f",),
}
ATTRS = {"xmm": "no-avx", "ymm": "avx,no-avx512f", "zmm": "avx512f"}
REGISTER_BYTES = {"xmm": "16", "ymm": "32", "zmm": "64"}
ARGUMENT_WITNESS = "cxx-vector512-local-target-argument"
XMM_PRESSURE_WITNESS = "cxx-vector512-local-target-xmm-pressure"
YMM_PRESSURE_WITNESS = "cxx-vector512-local-target-ymm-pressure"
MIXED_ROLLBACK_WITNESS = "cxx-vector512-local-target-mixed-rollback"
SRET_ROLLBACK_WITNESS = "cxx-vector512-local-target-sret-rollback"
RETURN_WITNESS = "cxx-vector512-local-target-return"
TU_ARGUMENT_WITNESS = "cxx-vector512-tu-argument"
MIXED_WIDTH_WITNESS = "cxx-vector512-mixed-width-arguments"
PAIR_WITNESS = "cxx-vector512-local-target-two-arguments"
TU_RETURN_WITNESS = "cxx-vector512-tu-return"


class Prefix(NamedTuple):
    doubles: int
    integers: int = 0
    hidden_result: bool = False


ARGUMENT_PREFIXES = (
    *(Prefix(n) for n in range(9)),
    Prefix(7, 5),
    Prefix(7, 6),
    Prefix(7, 4, hidden_result=True),
    Prefix(7, 5, hidden_result=True),
)
ARGUMENT_SYMBOLS = (
    *("consume" if n == 0 else f"consume{n}" for n in range(9)),
    "consume_mixed5",
    "consume_mixed6",
    "consume_sret4",
    "consume_sret5",
)
PAIR_PREFIXES = (0, 4, 6, 7, 8)
PAIR_SYMBOLS = tuple(f"consume_pair{n}" for n in PAIR_PREFIXES)
MIXED_PAIRS = {
    f"consume_{wide}_{n}": (n, widths)
    for wide, widths in (("smallfirst", (32, 64)), ("largefirst", (64, 32)))
    for n in (0, 6, 7, 8)
}
UNATTRIBUTED_SYMBOLS = ("consume_default", "produce_default")
SYMBOLS = (
    *ARGUMENT_SYMBOLS,
    *PAIR_SYMBOLS,
    *MIXED_PAIRS,
    "produce",
    *UNATTRIBUTED_SYMBOLS,
)

Endpoint = tuple[Mode, Target]
ENDPOINTS = tuple(product(MODES, TARGETS))
TRANSITIONS = tuple(product(ENDPOINTS, repeat=2))


def _argument(mode: Mode, target: Target, prefix: int) -> str:
    if mode != "avx512f" or prefix == 8:
        return "stack"
    if target == "xmm" and prefix >= 5:
        return f"xmm{8 - prefix}+stack"
    if target == "ymm" and prefix == 7:
        return "ymm1+stack"
    return target


def _pair(mode: Mode, target: Target, prefix: int) -> str:
    first = _argument(mode, target, prefix)
    if first == "stack":
        second = "stack+64"
    elif prefix == 7:
        second = "stack" if target == "zmm" else "stack+64"
    else:
        pieces = {"xmm": 4, "ymm": 2, "zmm": 1}[target]
        used = min(prefix + pieces, 8)
        second = "split-stack" if used == 8 else _argument(mode, target, used)
    return f"{first}/{second}"


def _mixed_pair(
    mode: Mode, target: Target, prefix: int, widths: tuple[int, int]
) -> str:
    frontend = machine = prefix
    stack_bytes = 0
    locations = []
    for width in widths:
        if width > {"base": 16, "avx": 32, "avx512f": 64}[mode] or frontend == 8:
            stack_bytes = (stack_bytes + width - 1) // width * width
            locations.append(f"stack+{stack_bytes}" if stack_bytes else "stack")
            stack_bytes += width
            continue
        frontend += 1
        chunk = min(width, int(REGISTER_BYTES[target]))
        pieces = width // chunk
        registers = min(pieces, 8 - machine)
        machine += registers
        if not registers:
            label = f"split-stack+{stack_bytes}" if stack_bytes else "split-stack"
        else:
            label = {16: "xmm", 32: "ymm", 64: "zmm"}[chunk]
            if width == 32:
                label = "small-" + label
            if registers < pieces:
                label += f"{registers}+stack"
        locations.append(label)
        stack_bytes += (pieces - registers) * chunk
    return "/".join(locations)


def placements(mode: Mode, target: Target) -> tuple[str, ...]:
    return (
        *(
            _argument(mode, target, doubles + (integers + hidden_result == 5))
            for doubles, integers, hidden_result in ARGUMENT_PREFIXES
        ),
        *(_pair(mode, target, prefix) for prefix in PAIR_PREFIXES),
        *(
            _mixed_pair(mode, target, prefix, widths)
            for prefix, widths in MIXED_PAIRS.values()
        ),
        target if mode == "avx512f" else "sret",
        _argument(mode, "zmm", 0),
        "zmm" if mode == "avx512f" else "sret",
    )


def representative(old: Endpoint, new: Endpoint) -> tuple[Endpoint, Endpoint]:
    def normalize(endpoint: Endpoint) -> Endpoint:
        mode, target = endpoint
        if mode == "base":
            return ("base", "xmm")
        if mode == "avx":
            return ("avx", "xmm" if target == "xmm" else "ymm")
        return endpoint

    return normalize(old), normalize(new)


def case_name(old: Endpoint, new: Endpoint) -> str:
    return f"{old[0]}-{old[1]}-to-{new[0]}-{new[1]}"


REPRESENTATIVES = tuple(dict.fromkeys(representative(*p) for p in TRANSITIONS))
