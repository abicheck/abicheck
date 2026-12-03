# SPDX-License-Identifier: Apache-2.0
"""Contextual spelling evidence for cached function signature views."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from ..model.return_evidence import CLANG_CONTEXTUAL_RETURN, contextual_return_spelling
from .parameter_spellings import enum_parameter_spellings

if TYPE_CHECKING:
    from ..model.declarations import Function


@dataclass(frozen=True)
class FunctionSignature:
    """One side's signature facts, read off its IR entity; ``None`` where the
    entity does not establish a value."""

    return_spelling: str | None
    param_types: tuple[str, ...] | None
    param_kinds: tuple[str, ...] | None
    ref_qualifier: str | None
    is_variadic: bool | None
    is_extern_c: bool | None = None
    is_noexcept: bool | None = None
    is_virtual: bool | None = None
    is_explicit: bool | None = None
    is_hidden_friend: bool | None = None
    hidden_friend_owner: str | None = None
    contract_attributes: tuple[str, ...] | None = None
    exception_spec: str | None = None
    vtable_index: int | None = None
    resolved_pack_index_types: tuple[str | None, ...] | None = None
    resolved_enum_types: tuple[str | None, ...] | None = None
    resolved_return_spelling: str | None = None
    resolved_pack_index_return: str | None = None


def contextual_signature(
    signature: FunctionSignature, fn: Function, enum_names: frozenset[str]
) -> FunctionSignature:
    resolved = enum_parameter_spellings(fn, enum_names)
    identities = fn.return_type_identities_fact
    ret = (
        contextual_return_spelling(fn)
        if identities is not None and identities.producer == CLANG_CONTEXTUAL_RETURN
        else None
    )
    if resolved or ret is not None:
        return replace(
            signature, resolved_enum_types=resolved, resolved_return_spelling=ret
        )
    return signature
