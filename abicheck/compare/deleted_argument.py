# SPDX-License-Identifier: Apache-2.0
"""Compare matching Clang C++ record transports on Linux LP64."""

from __future__ import annotations

import re

from ..diff_helpers import make_change
from ..model.call_interface import (
    CLANG_DELETED_ARGUMENT_PREFIX,
    CLANG_RECORD_CALL_PREFIX,
    SYSV_AMD64,
)
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Function
from ..model.snapshot import AbiSnapshot
from .call_axis_shadow import abi_of

_CALL = re.compile(r"\(([^()]*)\) -> (sret|i32|i64|void)")


def _different_transport(before: str, after: str) -> bool:
    """Require an actual indirect/direct transition, not just a width change."""
    a, b = _CALL.fullmatch(before), _CALL.fullmatch(after)
    if not a or not b:
        return False
    left = a[1].split(", ") if a[1] else []
    right = b[1].split(", ") if b[1] else []
    if any(t not in {"ptr", "i32", "i64", "i64x2"} for t in left + right):
        return False
    if a[2] != b[2] and "sret" in {a[2], b[2]}:
        return "void" not in {a[2], b[2]}
    # A two-word record on AMD64 can expand into two adjacent operands.
    # Look for an invisible reference even when the operand count changes.
    if left.count("ptr") != right.count("ptr"):
        return True
    return len(left) == len(right) and any(
        (x == "ptr") != (y == "ptr") for x, y in zip(left, right, strict=True)
    )


def _machine(s: AbiSnapshot) -> str:
    if s.ast_producer != "clang":
        return ""
    if abi_of(s) == SYSV_AMD64:
        return "x86_64"
    if (
        s.platform in (None, "elf")
        and s.elf
        and s.elf.machine == "EM_AARCH64"
        and s.elf.elf_class == 64
    ):
        return "aarch64"
    return ""


def deleted_argument_change(
    symbol: str, before: Function, after: Function, old: AbiSnapshot, new: AbiSnapshot
) -> Change | None:
    if not old.ast_toolchain or not new.ast_toolchain:
        return None
    # Preserve the original unary findings when comparing older dumps.
    legacy = CLANG_DELETED_ARGUMENT_PREFIX + symbol
    previous, current = old.ast_toolchain.get(legacy), new.ast_toolchain.get(legacy)
    if previous and current:
        if (
            len(before.params) != 1
            or len(after.params) != 1
            or frozenset((previous, current))
            not in (
                {"direct i32", "invisible reference"},
                {"direct i64", "invisible reference"},
            )
            or not all(_machine(s) == "x86_64" for s in (old, new))
        ):
            return None
    else:
        machine = _machine(old)
        if not machine:
            return None
        key = CLANG_RECORD_CALL_PREFIX + machine + ":" + symbol
        previous, current = old.ast_toolchain.get(key), new.ast_toolchain.get(key)
        if (
            not previous
            or not current
            or previous == current
            or _machine(new) != machine
            or not _different_transport(previous, current)
        ):
            return None
    if before.return_type != after.return_type or [p.type for p in before.params] != [
        p.type for p in after.params
    ]:
        return None
    return make_change(
        ChangeKind.CALLING_CONVENTION_CHANGED,
        symbol=symbol,
        name=after.name,
        old=previous,
        new=current,
        description=f"C++ by-value transport changed from {previous} to {current}",
    )
