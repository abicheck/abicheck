# SPDX-License-Identifier: Apache-2.0
"""Structured initializer observations beside the raw Clang source spelling."""

from __future__ import annotations

from typing import Any

from ...extract.headers.clang.integer_literal_value import initialized_int_value
from ...extract.headers.clang.string_literal_bytes import initialized_string_bytes
from ..source_abi import (
    CONSTEXPR_INTEGER_VALUE,
    CONSTEXPR_STRING_BYTES,
    SYCL_STATIC_CONST,
)


def device_static_const_integer(node: dict[str, Any]) -> int | None:
    """Read a literal-initialized integral constant with declared static storage."""
    if node.get("storageClass") == "static" and not node.get("tls"):
        return initialized_int_value(node, require_constexpr=False)
    return None


def constexpr_literal_relations(node: dict[str, Any]) -> dict[str, str]:
    if not node.get("constexpr"):
        if (integer := device_static_const_integer(node)) is not None:
            return {CONSTEXPR_INTEGER_VALUE: str(integer), SYCL_STATIC_CONST: "true"}
        return {}
    if (content := initialized_string_bytes(node)) is not None:
        return {CONSTEXPR_STRING_BYTES: content.hex()}
    if (integer := initialized_int_value(node)) is not None:
        return {CONSTEXPR_INTEGER_VALUE: str(integer)}
    return {}
