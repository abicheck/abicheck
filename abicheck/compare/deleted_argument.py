# SPDX-License-Identifier: Apache-2.0
"""Compare matching Clang C++ record transports on Linux LP64."""

from __future__ import annotations

from ..diff_helpers import make_change
from ..model.call_interface import (
    CLANG_DELETED_ARGUMENT_PREFIX,
    CLANG_RECORD_CALL_PREFIX,
    SYSV_AMD64,
)
from ..model.call_transport import RecordCall
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Function
from ..model.snapshot import AbiSnapshot
from .call_axis_shadow import abi_of


def _different_transport(before: str, after: str, arity: int | None = None) -> bool:
    """Require an actual indirect/direct transition, not just a width change."""
    a, b = RecordCall.decode(before), RecordCall.decode(after)
    if not a or not b:
        return False
    left, right = a.arguments, b.arguments
    if a.result != b.result and "sret" in {a.result, b.result}:
        return "void" not in {a.result, b.result}
    # An invisible reference consumes one source parameter. Between two
    # pointers, n integer operands can represent ceil(n/2)..n parameters
    # because an AMD64 record may expand to two words. Only report a
    # transition if no common placement of the pointers is possible.
    if "ptr" not in left and "ptr" not in right:
        return False
    a_runs, b_runs = _direct_runs(left), _direct_runs(right)
    if len(a_runs) != len(b_runs):
        return True
    low = high = len(a_runs) - 1
    for x, y in zip(a_runs, b_runs, strict=True):
        minimum, maximum = (max(x, y) + 1) // 2, min(x, y)
        if minimum > maximum:
            return True
        low += minimum
        high += maximum
    return arity is not None and not low <= arity <= high


def _direct_runs(args: tuple[str, ...]) -> list[int]:
    runs = [0]
    for arg in args:
        if arg == "ptr":
            runs.append(0)
        else:
            runs[-1] += 1
    return runs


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
            or not _different_transport(previous, current, len(before.params))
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
