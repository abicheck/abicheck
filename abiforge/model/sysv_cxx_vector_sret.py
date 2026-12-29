# SPDX-License-Identifier: Apache-2.0
"""SysV result pointer, mixed aggregate rollback and a trailing AVX vector."""

from __future__ import annotations

from itertools import product

from abiforge.model.sysv_cxx_wide_vector import MODES, Mode

WITNESS = "cxx-wide-vector-sret-mixed-bank-rollback"
TRANSITIONS = tuple(product(MODES, (False, True), (False, True)))


def case_name(mode: Mode, old_sret: bool, new_sret: bool) -> str:
    old = "sret" if old_sret else "direct"
    new = "sret" if new_sret else "direct"
    return f"{mode}-{old}-to-{new}"


def representative(
    mode: Mode, old_sret: bool, new_sret: bool
) -> tuple[Mode, bool, bool]:
    canonical = (
        "base" if not old_sret and not new_sret else ("avx" if mode == "avx2" else mode)
    )
    return canonical, old_sret, new_sret


def placement(mode: Mode, sret: bool) -> tuple[str, str, str]:
    if not sret:
        return "rax", "gpr+sse", "stack"
    return "sret", "stack", "stack" if mode == "base" else "ymm7"


REPRESENTATIVES = tuple(dict.fromkeys(representative(*p) for p in TRANSITIONS))
