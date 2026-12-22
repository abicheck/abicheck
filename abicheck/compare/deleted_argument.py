# SPDX-License-Identifier: Apache-2.0
"""Compare observed, matching by-value C++ parameters on SysV AMD64."""

from __future__ import annotations

from ..diff_helpers import make_change
from ..model.call_interface import CLANG_DELETED_ARGUMENT_PREFIX, SYSV_AMD64
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Function
from ..model.snapshot import AbiSnapshot
from .call_axis_shadow import abi_of


def deleted_argument_change(
    symbol: str, before: Function, after: Function, old: AbiSnapshot, new: AbiSnapshot
) -> Change | None:
    if (
        len(before.params) != 1
        or len(after.params) != 1
        or before.params[0].type != after.params[0].type
        or before.return_type != after.return_type
        or not old.ast_toolchain
        or not new.ast_toolchain
    ):
        return None
    key = CLANG_DELETED_ARGUMENT_PREFIX + symbol
    previous = old.ast_toolchain.get(key)
    current = new.ast_toolchain.get(key)
    if frozenset((previous, current)) not in (
        {"direct i32", "invisible reference"},
        {"direct i64", "invisible reference"},
    ):
        return None
    if not all(
        s.ast_producer == "clang" and abi_of(s) == SYSV_AMD64 for s in (old, new)
    ):
        return None
    return make_change(
        ChangeKind.CALLING_CONVENTION_CHANGED,
        symbol=symbol,
        name=after.name,
        old=previous,
        new=current,
        description=f"C++ by-value parameter transport changed from {previous} to {current}",
    )
