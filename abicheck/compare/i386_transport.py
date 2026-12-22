# SPDX-License-Identifier: Apache-2.0
"""Compare confirmed Linux i386 transports for the same C signature."""

from __future__ import annotations

from ..diff_helpers import make_change
from ..model.call_interface import CLANG_I386_CALL_PREFIX
from ..model.call_transport import I386Call
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Function
from ..model.snapshot import AbiSnapshot


def i386_transport_change(
    symbol: str, before: Function, after: Function, old: AbiSnapshot, new: AbiSnapshot
) -> Change | None:
    if (
        old.elf is None
        or old.elf.machine != "EM_386"
        or old.elf.elf_class != 32
        or new.elf is None
        or new.elf.machine != "EM_386"
        or new.elf.elf_class != 32
        or old.ast_producer != "clang"
        or new.ast_producer != "clang"
        or not old.ast_toolchain
        or not new.ast_toolchain
    ):
        return None
    key = CLANG_I386_CALL_PREFIX + symbol
    a, b = old.ast_toolchain.get(key), new.ast_toolchain.get(key)
    if (
        not a
        or not b
        or a == b
        or before.return_type != after.return_type
        or [p.type for p in before.params] != [p.type for p in after.params]
    ):
        return None
    left, right = I386Call.decode(a), I386Call.decode(b)
    if not left or not right:
        return None
    if left.result != right.result and {left.result, right.result} not in (
        {"sret", "i32"},
        {"sret", "i64"},
    ):
        return None
    if any(call.registers > len(before.params) for call in (left, right)):
        return None
    return make_change(
        ChangeKind.CALLING_CONVENTION_CHANGED,
        symbol=symbol,
        name=after.name,
        old=a,
        new=b,
        description=f"Linux i386 C call changed from {a} to {b}",
    )
