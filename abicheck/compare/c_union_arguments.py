# SPDX-License-Identifier: Apache-2.0
"""Report compiler-observed changes in C union parameter and result transport."""

from __future__ import annotations

from ..diff_helpers import make_change
from ..model.call_interface import (
    CLANG_SYSV_UNION_ARGUMENT_PREFIX,
    CLANG_SYSV_UNION_RESULT_PREFIX,
    SYSV_AMD64,
)
from ..model.cc_attributes import is_cc_attribute
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Function
from ..model.snapshot import AbiSnapshot
from .call_axis_shadow import abi_of


def union_argument_transport_change(
    symbol: str, before: Function, after: Function, old: AbiSnapshot, new: AbiSnapshot
) -> Change | None:
    if (
        old.language_profile != "c"
        or new.language_profile != "c"
        or abi_of(old) != SYSV_AMD64
        or abi_of(new) != SYSV_AMD64
        or any(
            is_cc_attribute(attr) and attr != "sysv_abi"
            for fn in (before, after)
            for attr in (fn.contract_attributes or ())
        )
    ):
        return None
    observed = (
        (
            "argument",
            CLANG_SYSV_UNION_ARGUMENT_PREFIX,
            [p.type for p in before.params] == [p.type for p in after.params],
        ),
        (
            "result",
            CLANG_SYSV_UNION_RESULT_PREFIX,
            before.return_type == after.return_type,
        ),
    )
    old_facts, new_facts = old.ast_toolchain or {}, new.ast_toolchain or {}
    for role, prefix, same_declaration in observed:
        if not same_declaration:
            continue
        key = prefix + symbol
        previous, current = old_facts.get(key), new_facts.get(key)
        if previous and current and previous != current:
            return make_change(
                ChangeKind.CALLING_CONVENTION_CHANGED,
                symbol=symbol,
                name=after.name,
                old=previous,
                new=current,
                description=f"C union {role} transport changed from {previous} to {current}",
            )
    return None
