# SPDX-License-Identifier: Apache-2.0
"""Paired contextual callable alias types for matched public functions."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from ..model.callback_noexcept import callable_pointer_type
from .declined_comparisons import record_declined

if TYPE_CHECKING:
    from ..model.declarations import Function
    from .function_signature_context import FunctionSignature


def with_callable_alias_spellings(
    mangled: str,
    old: FunctionSignature,
    new: FunctionSignature,
    left: Function,
    right: Function,
) -> tuple[FunctionSignature, FunctionSignature]:
    before, after = old.param_types, new.param_types
    if before is None or after is None or len(before) != len(after):
        return old, new
    left_types, right_types = None, None
    for i, (a, b, p, q) in enumerate(zip(before, after, left.params, right.params)):
        if p.resolved_callable_type is None and q.resolved_callable_type is None:
            continue
        resolved_a = p.resolved_callable_type or callable_pointer_type(a)
        resolved_b = q.resolved_callable_type or callable_pointer_type(b)
        if resolved_a is None or resolved_b is None:
            if a == b:
                record_declined(
                    mangled,
                    "callable parameter alias target not established on one side",
                )
            continue
        if left_types is None or right_types is None:
            left_types, right_types = list(before), list(after)
        left_types[i], right_types[i] = resolved_a, resolved_b
    if left_types is None or right_types is None:
        return old, new
    return replace(old, param_types=tuple(left_types)), replace(
        new, param_types=tuple(right_types)
    )
