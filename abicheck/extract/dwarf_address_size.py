# SPDX-License-Identifier: Apache-2.0
"""The size of a DWARF pointer or reference type."""

from __future__ import annotations

from typing import Any

from ..dwarf_utils import attr_constant

_ADDRESS_TAGS = frozenset(
    {"DW_TAG_pointer_type", "DW_TAG_reference_type", "DW_TAG_rvalue_reference_type"}
)


def address_type_size(die: Any, CU: Any) -> int | None:
    """The size of a pointer or reference. Clang leaves out the attribute, and
    DWARF then gives it the size of an address of its unit (section 5.3)."""
    if "DW_AT_byte_size" in die.attributes or die.tag not in _ADDRESS_TAGS:
        return attr_constant(die, "DW_AT_byte_size")
    size = getattr(getattr(CU, "header", None), "address_size", None)
    return size if isinstance(size, int) and size > 0 else None
