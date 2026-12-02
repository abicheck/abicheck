# SPDX-License-Identifier: Apache-2.0
"""DWARF type spelling for C++ pointers to data members."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any, TypeVar

from ..dwarf_utils import (
    attr_str,
    pointer_or_subroutine_spelling,
    resolve_die_ref,
    resolve_type_die,
    unwrap_cv_typedef,
)

_MEMBER_POINTER = "DW_TAG_ptr_to_member_type"
INDIRECT_TYPE_TAGS = frozenset(
    {"DW_TAG_pointer_type", "DW_TAG_subroutine_type", _MEMBER_POINTER}
)
_RECORD_TAGS = frozenset(
    {"DW_TAG_structure_type", "DW_TAG_class_type", "DW_TAG_union_type"}
)
_ROOT_TAGS = frozenset(
    {"DW_TAG_compile_unit", "DW_TAG_partial_unit", "DW_TAG_type_unit"}
)
_ARRAY_BOUNDS = re.compile(r"(?:\[\d*\])+$")
_Size = TypeVar("_Size")


def _owner_name(die: Any, cu: Any) -> str | None:
    try:
        owner = resolve_die_ref(die, "DW_AT_containing_type", cu)
        if owner.tag not in _RECORD_TAGS:
            return None
        components = []
        while owner is not None and owner.tag not in _ROOT_TAGS:
            name = attr_str(owner, "DW_AT_name")
            if not name or (
                owner.tag not in _RECORD_TAGS and owner.tag != "DW_TAG_namespace"
            ):
                return None
            components.append(name)
            owner = owner.get_parent()
    except Exception:  # noqa: BLE001 - incomplete owner links are unknown
        return None
    return "::".join(reversed(components))


def indirect_type_name(
    die: Any, cu: Any, resolve_name: Callable[[Any], str | None]
) -> str:
    if die.tag != _MEMBER_POINTER:
        return pointer_or_subroutine_spelling(die, cu, resolve_name)
    member = unwrap_cv_typedef(resolve_type_die(die, cu), cu)
    if member is None or member.tag == "DW_TAG_subroutine_type":
        return _MEMBER_POINTER
    owner = _owner_name(die, cu)
    name = resolve_name(die)
    if not owner or not name:
        return _MEMBER_POINTER
    if member.tag == "DW_TAG_array_type" and (bounds := _ARRAY_BOUNDS.search(name)):
        return f"{name[: bounds.start()].rstrip()} ({owner}::*){bounds[0]}"
    return f"{name} {owner}::*"


def typedef_info(
    die: Any, cu: Any, name: str, inner: tuple[str, _Size]
) -> tuple[str, _Size]:
    """Use the decoded member pointer for signatures while retaining typedef declarations."""
    if name and "::*" in inner[0]:
        target = unwrap_cv_typedef(die, cu)
        if target is not None and target.tag == _MEMBER_POINTER:
            return inner
    return (name or inner[0], inner[1])


def qualify_member_pointer(die: Any, cu: Any, name: str, qualifier: str) -> str | None:
    """Attach an outer qualifier to the member-pointer declarator itself."""
    if "::*" not in name:
        return None
    target = unwrap_cv_typedef(resolve_type_die(die, cu), cu)
    if target is None or target.tag != _MEMBER_POINTER:
        return None
    if (bounds := _ARRAY_BOUNDS.search(name)) and name[bounds.start() - 1] == ")":
        end = bounds.start() - 1
        return f"{name[:end]} {qualifier}{name[end:]}"
    return f"{name} {qualifier}"
