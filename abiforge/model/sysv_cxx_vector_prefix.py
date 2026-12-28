# SPDX-License-Identifier: Apache-2.0
"""Same-target C++ vector placement after a padded or mixed prefix."""

from __future__ import annotations

from itertools import product

from abiforge.model.sysv_cxx_wide_vector import MODES, Mode

WITNESS = "cxx-wide-vector-prefix-reclassification"
DESTRUCTOR_WITNESS = "cxx-wide-vector-prefix-invisible-reference"

TRANSITIONS = tuple(product(MODES, (False, True), (False, True)))


def case_name(
    mode: Mode, old_mixed: bool, new_mixed: bool, *, destructor: bool = False
) -> str:
    alternate = "destructor" if destructor else "mixed"
    old = alternate if old_mixed else "padded"
    new = alternate if new_mixed else "padded"
    return f"{mode}-{old}-to-{new}"


def representative(
    mode: Mode, old_mixed: bool, new_mixed: bool
) -> tuple[Mode, bool, bool]:
    canonical = (
        "base"
        if not old_mixed and not new_mixed
        else ("avx" if mode == "avx2" else mode)
    )
    return canonical, old_mixed, new_mixed


def placement(mode: Mode, mixed: bool, *, destructor: bool = False) -> tuple[str, str]:
    if not mixed:
        return "xmm7", "stack"
    return ("indirect-stack" if destructor else "stack"), (
        "stack" if mode == "base" else "ymm7"
    )


REPRESENTATIVES = tuple(dict.fromkeys(representative(*p) for p in TRANSITIONS))
