# SPDX-License-Identifier: Apache-2.0
"""The declaration extensions captured from and restored to functions."""

from collections.abc import Callable, Iterable
from typing import Any

from ..model.declarations import Function
from .callable_alias_parameters import (
    MEMBER_POINTER_OWNERS,
    RESOLVED_CALLABLE_PARAMETERS,
    RESOLVED_MEMBER_POINTER_REFERENCES,
    RESOLVED_MEMBER_POINTER_TYPES,
    capture_callable_parameters,
    capture_member_pointer_owners,
    capture_member_pointer_references,
    capture_member_pointer_types,
    restore_callable_parameters,
    restore_member_pointer_owners,
    restore_member_pointer_references,
    restore_member_pointer_types,
)
from .callback_noexcept_specs import (
    CALLBACK_NOEXCEPT_SPECS,
    MEMBER_POINTER_SPECS,
    capture_callback_specs,
    capture_member_pointer_specs,
    restore_callback_specs,
    restore_member_pointer_specs,
)
from .declared_language_linkage import (
    DECLARED_LANGUAGE_LINKAGE,
    capture_declared_linkage,
    restore_declared_linkage,
)
from .extension_fact_catalog import (
    RESOLVED_PACK_INDEX_PARAMETERS,
    RESOLVED_PACK_INDEX_RETURNS,
)
from .extension_fact_types import ExtensionFact
from .module_function_exports import (
    MODULE_FUNCTION_EXPORTS,
    capture_module_exports,
    restore_module_exports,
)
from .pack_index_parameters import (
    capture_pack_index_returns,
    capture_pack_index_types,
    restore_pack_index_returns,
    restore_pack_index_types,
)

__all__ = ["FUNCTION_FACTS"]

_FunctionFact = tuple[
    ExtensionFact[Any],
    Callable[[Iterable[Function]], Any],
    Callable[[Iterable[Function], Any], None],
    str,
]

FUNCTION_FACTS: tuple[_FunctionFact, ...] = (
    (
        DECLARED_LANGUAGE_LINKAGE,
        capture_declared_linkage,
        restore_declared_linkage,
        "declared language linkage",
    ),
    (
        MODULE_FUNCTION_EXPORTS,
        capture_module_exports,
        restore_module_exports,
        "module function exports",
    ),
    (
        RESOLVED_PACK_INDEX_PARAMETERS,
        capture_pack_index_types,
        restore_pack_index_types,
        "pack-index parameter types",
    ),
    (
        RESOLVED_PACK_INDEX_RETURNS,
        capture_pack_index_returns,
        restore_pack_index_returns,
        "pack-index return types",
    ),
    (
        CALLBACK_NOEXCEPT_SPECS,
        capture_callback_specs,
        restore_callback_specs,
        "callback noexcept specifications",
    ),
    (
        MEMBER_POINTER_SPECS,
        capture_member_pointer_specs,
        restore_member_pointer_specs,
        "member function pointer qualifiers",
    ),
    (
        RESOLVED_CALLABLE_PARAMETERS,
        capture_callable_parameters,
        restore_callable_parameters,
        "resolved callable alias parameters",
    ),
    (
        MEMBER_POINTER_OWNERS,
        capture_member_pointer_owners,
        restore_member_pointer_owners,
        "member pointer owners",
    ),
    (
        RESOLVED_MEMBER_POINTER_REFERENCES,
        capture_member_pointer_references,
        restore_member_pointer_references,
        "resolved member pointer references",
    ),
    (
        RESOLVED_MEMBER_POINTER_TYPES,
        capture_member_pointer_types,
        restore_member_pointer_types,
        "resolved by-value member pointer types",
    ),
)
