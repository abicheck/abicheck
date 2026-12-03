# SPDX-License-Identifier: Apache-2.0
"""DWARF type spelling for C++ pointers to members."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any, TypeVar

from ..dwarf_utils import (
    attr_str,
    pointer_or_subroutine_spelling,
    resolve_die_ref,
    resolve_type_die,
    subroutine_calling_convention,
    unwrap_cv_typedef,
)
from ..model.cc_attributes import function_type_text
from .dwarf_member_functions import member_pointer_qualifiers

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
    owner = _owner_name(die, cu)
    if member is None or not owner:
        return _MEMBER_POINTER
    if member.tag == "DW_TAG_subroutine_type":
        return _function_pointer_name(member, cu, owner, resolve_name)
    name = resolve_name(die)
    if not name:
        return _MEMBER_POINTER
    if member.tag == "DW_TAG_array_type" and (bounds := _ARRAY_BOUNDS.search(name)):
        return f"{name[: bounds.start()].rstrip()} ({owner}::*){bounds[0]}"
    return f"{name} {owner}::*"


def _function_pointer_name(
    member: Any, cu: Any, owner: str, resolve_name: Callable[[Any], str | None]
) -> str:
    signature = member_pointer_qualifiers(member, cu)
    if signature is None:
        return _MEMBER_POINTER
    implicit, qualifiers = signature
    params = []
    object_seen = varargs = False
    for child in member.iter_children():
        if child.tag == "DW_TAG_formal_parameter":
            if child.offset == implicit.offset:
                object_seen = True
            else:
                params.append(resolve_name(child) or "?")
        elif child.tag == "DW_TAG_unspecified_parameters":
            varargs = True
    if not object_seen:
        return _MEMBER_POINTER
    return function_type_text(
        resolve_name(member) or ("?" if "DW_AT_type" in member.attributes else "void"),
        params,
        pointer=True,
        varargs=varargs,
        convention=subroutine_calling_convention(member),
        member_owner=owner,
        qualifiers=qualifiers,
    )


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
    member = unwrap_cv_typedef(resolve_type_die(target, cu), cu)
    if member is not None and member.tag == "DW_TAG_subroutine_type":
        owner = _owner_name(target, cu)
        declarator = f"({owner}::*"
        if not owner or name.count(declarator) != 1:
            return _MEMBER_POINTER
        end = name.find(")", name.index(declarator) + len(declarator))
        return f"{name[:end]} {qualifier}{name[end:]}" if end >= 0 else _MEMBER_POINTER
    if (bounds := _ARRAY_BOUNDS.search(name)) and name[bounds.start() - 1] == ")":
        end = bounds.start() - 1
        return f"{name[:end]} {qualifier}{name[end:]}"
    return f"{name} {qualifier}"
