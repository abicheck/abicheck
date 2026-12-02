# SPDX-License-Identifier: Apache-2.0
"""Compiler-observed forms of a named lambda's call operator."""

from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .snapshot import AbiSnapshot


class LambdaCallKind(StrEnum):
    MEMBER = "member"
    STATIC = "static"
    EXPLICIT_OBJECT = "explicit_object"
    DEDUCED_EXPLICIT_OBJECT = "deduced_explicit_object"
    CONST_LVALUE_EXPLICIT_OBJECT = "const_lvalue_explicit_object"
    LVALUE_EXPLICIT_OBJECT = "lvalue_explicit_object"
    VOLATILE_LVALUE_EXPLICIT_OBJECT = "volatile_lvalue_explicit_object"
    CONST_VOLATILE_LVALUE_EXPLICIT_OBJECT = "const_volatile_lvalue_explicit_object"
    VALUE_EXPLICIT_OBJECT = "value_explicit_object"
    CONST_RVALUE_EXPLICIT_OBJECT = "const_rvalue_explicit_object"
    VOLATILE_RVALUE_EXPLICIT_OBJECT = "volatile_rvalue_explicit_object"
    CONST_VOLATILE_RVALUE_EXPLICIT_OBJECT = "const_volatile_rvalue_explicit_object"


def legacy_static_flags(kinds: dict[str, str] | None) -> dict[str, bool] | None:
    if kinds is None:
        return None
    return {
        name: kind == LambdaCallKind.STATIC
        for name, kind in kinds.items()
        if kind in {LambdaCallKind.MEMBER, LambdaCallKind.STATIC}
    }


def observed_lambda_call_kinds(snapshot: AbiSnapshot) -> dict[str, str] | None:
    if snapshot.lambda_call_kinds is not None:
        return snapshot.lambda_call_kinds
    if snapshot.lambda_call_static is None:
        return None
    # The older boolean table excluded explicit object parameters.
    return {
        name: LambdaCallKind.STATIC if static else LambdaCallKind.MEMBER
        for name, static in snapshot.lambda_call_static.items()
    }
