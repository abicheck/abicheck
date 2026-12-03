# SPDX-License-Identifier: Apache-2.0
"""Declaration extension codecs projected onto functions."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from ..model.declarations import Function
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

FUNCTION_EXTENSION_FACTS: tuple[
    tuple[
        ExtensionFact[Any],
        Callable[[Iterable[Function]], Any],
        Callable[[Iterable[Function], Any], None],
        str,
    ],
    ...,
] = (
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
)
