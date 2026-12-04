# SPDX-License-Identifier: Apache-2.0
"""Paired contextual callable alias types for matched public functions."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from ..model.callback_noexcept import (
    callable_pointer_type,
    member_pointer_type_with_owner,
)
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
        ref_a = p.resolved_member_pointer_reference
        ref_b = q.resolved_member_pointer_reference
        if ref_a is not None and ref_b is not None:
            if (ref_a, ref_b) != (a, b):
                if left_types is None or right_types is None:
                    left_types, right_types = list(before), list(after)
                left_types[i], right_types[i] = ref_a, ref_b
            continue
        owner_a, owner_b = p.member_pointer_owner, q.member_pointer_owner
        alias_a, alias_b = p.resolved_callable_type, q.resolved_callable_type
        resolved_a: str | None
        resolved_b: str | None
        if alias_a is None and alias_b is None:
            if owner_a is None or owner_b is None or (a == b and owner_a == owner_b):
                continue
            resolved_a, resolved_b = a, b
        else:
            resolved_a = alias_a or callable_pointer_type(a)
            resolved_b = alias_b or callable_pointer_type(b)
            if resolved_a is None or resolved_b is None:
                if a == b:
                    record_declined(
                        mangled,
                        "callable parameter alias target not established on one side",
                    )
                continue
        if (
            owner_a is not None
            and owner_b is not None
            and (owner_a != owner_b or resolved_a != resolved_b)
        ):
            canonical_a = member_pointer_type_with_owner(resolved_a, owner_a)
            canonical_b = member_pointer_type_with_owner(resolved_b, owner_b)
            if canonical_a is not None and canonical_b is not None:
                resolved_a, resolved_b = canonical_a, canonical_b
        if resolved_a == a and resolved_b == b:
            continue
        if left_types is None or right_types is None:
            left_types, right_types = list(before), list(after)
        left_types[i], right_types[i] = resolved_a, resolved_b
    if left_types is None or right_types is None:
        return old, new
    return replace(old, param_types=tuple(left_types)), replace(
        new, param_types=tuple(right_types)
    )
