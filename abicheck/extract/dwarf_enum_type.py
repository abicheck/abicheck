# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""What an enumeration DIE says about its underlying type and its scope."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

__all__ = ["enum_type_facts"]

#: ``DW_AT_type`` and ``DW_AT_enum_class`` on an enumeration came with DWARF 3
#: and 4. An older unit cannot say that an enum is not scoped.
_ENUM_CLASS_SINCE = 4


def enum_type_facts(
    die: Any, CU: Any, resolve_type: Callable[[Any, Any], tuple[str, int]]
) -> tuple[str, bool | None]:
    """``(underlying type, is scoped)`` of enumeration *die*.

    ``is_scoped`` is ``None``, not determined, unless the DIE names its
    underlying type and the unit's DWARF version has ``DW_AT_enum_class``. The
    type falls back to ``"int"`` when the DIE does not name it.
    """
    if "DW_AT_type" not in die.attributes:
        return "int", None
    underlying, _ = resolve_type(die, CU)
    scoped = die.attributes.get("DW_AT_enum_class")
    if scoped is not None:
        return underlying, bool(scoped.value)
    version = CU.header.version if hasattr(CU, "header") else 0
    return underlying, False if version >= _ENUM_CLASS_SINCE else None
