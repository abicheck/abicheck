# SPDX-License-Identifier: Apache-2.0
"""Contextual spelling evidence for cached function signature views."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from ..model.return_evidence import contextual_return_spelling
from .parameter_spellings import enum_parameter_spellings

if TYPE_CHECKING:
    from ..model.declarations import Function
    from .function_signature import FunctionSignature


def contextual_signature(
    signature: FunctionSignature, fn: Function, enum_names: frozenset[str]
) -> FunctionSignature:
    resolved = enum_parameter_spellings(fn, enum_names)
    ret = contextual_return_spelling(fn)
    if resolved or ret is not None:
        return replace(
            signature, resolved_enum_types=resolved, resolved_return_spelling=ret
        )
    return signature
