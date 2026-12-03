# SPDX-License-Identifier: Apache-2.0
"""DWARF type spelling for C++ pointers to members."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from ..dwarf_utils import (
    array_extents,
    attr_str,
    base_type_name,
    has_unevaluable_bound,
    pointer_or_subroutine_spelling,
    resolve_die_ref,
    resolve_type_die,
    subroutine_calling_convention,
    unwrap_cv_typedef,
)
from ..model.cc_attributes import function_type_suffix
from .dwarf_member_functions import member_pointer_qualifiers

_MEMBER_POINTER = "DW_TAG_ptr_to_member_type"
INDIRECT_TYPE_TAGS = frozenset(
    {"DW_TAG_pointer_type", "DW_TAG_subroutine_type", _MEMBER_POINTER}
)
_RECORD_TAGS = frozenset(
    {"DW_TAG_structure_type", "DW_TAG_class_type", "DW_TAG_union_type"}
)
_SCOPE_TAGS = _RECORD_TAGS | {"DW_TAG_namespace"}
_ENUM = "DW_TAG_enumeration_type"
_ROOT_TAGS = frozenset(
    {"DW_TAG_compile_unit", "DW_TAG_partial_unit", "DW_TAG_type_unit"}
)
_SIGNATURE_QUALIFIERS = {
    "DW_TAG_const_type": "const",
    "DW_TAG_volatile_type": "volatile",
}
_SIGNATURE_INDIRECTIONS = {
    "DW_TAG_pointer_type": "*",
    "DW_TAG_reference_type": "&",
    "DW_TAG_rvalue_reference_type": "&&",
}
_ARRAY_BOUNDS = re.compile(r"(?:\[\d*\])+$")
_Size = TypeVar("_Size")


def _scoped_name(die: Any) -> str | None:
    try:
        components: list[str] = []
        while die is not None and die.tag not in _ROOT_TAGS:
            if components and die.tag not in _SCOPE_TAGS:
                return None
            if not (name := attr_str(die, "DW_AT_name")):
                return None
            components.append(name)
            die = die.get_parent()
    except Exception:  # noqa: BLE001 - incomplete parent links are unknown
        return None
    return "::".join(reversed(components))


def _owner_name(die: Any, cu: Any) -> str | None:
    try:
        owner = resolve_die_ref(die, "DW_AT_containing_type", cu)
    except Exception:  # noqa: BLE001 - incomplete owner links are unknown
        return None
    return (
        _scoped_name(owner) if owner is not None and owner.tag in _RECORD_TAGS else None
    )


def _with_postfix(declarator: str, suffix: str) -> str:
    """Group a pointer or reference before appending an array or function suffix."""
    if declarator.startswith(("*", "&")):
        declarator = f"({declarator})"
    return declarator + suffix


@dataclass(frozen=True)
class _SignatureTypes:
    cu: Any
    resolve_name: Callable[[Any], str | None]

    def component(self, die: Any) -> str | None:
        return self.qualified(resolve_type_die(die, self.cu), 0) or self.resolve_name(
            die
        )

    def qualified(  # noqa: PLR0911
        self,
        target: Any,
        depth: int,
        declarator: str = "",
        qualifiers: tuple[str, ...] = (),
        *,
        scoped: bool = False,
    ) -> str | None:
        """Recover scoped nominal types, preserving the declarator's binding."""
        if target is None or depth > 8:
            return None
        tag = target.tag
        if tag in _RECORD_TAGS or tag == _ENUM:
            name = _scoped_name(target)
            if name and (scoped or "::" in name):
                nominal = f"enum {name}" if tag == _ENUM else name
                return " ".join((*qualifiers, nominal, declarator)).rstrip()
            return None
        if tag == "DW_TAG_base_type" and scoped:
            return " ".join((*qualifiers, base_type_name(target), declarator)).rstrip()
        if tag == "DW_TAG_subroutine_type" and declarator and not qualifiers:
            return self.callback(target, depth, declarator, scoped=scoped)
        inner = resolve_type_die(target, self.cu)
        if tag == "DW_TAG_array_type":
            if "DW_AT_GNU_vector" in target.attributes or has_unevaluable_bound(target):
                return None
            extents = array_extents(target) or (None,)
            bounds = "".join("[]" if n is None else f"[{n}]" for n in extents)
            return self.qualified(
                inner,
                depth + 1,
                _with_postfix(declarator, bounds),
                qualifiers,
                scoped=scoped,
            )
        if tag == "DW_TAG_typedef":
            return self.qualified(
                inner, depth + 1, declarator, qualifiers, scoped=scoped
            )
        if qualifier := _SIGNATURE_QUALIFIERS.get(tag):
            return self.qualified(
                inner, depth + 1, declarator, (*qualifiers, qualifier), scoped=scoped
            )
        if operator := _SIGNATURE_INDIRECTIONS.get(tag):
            pointer = " ".join((operator, *qualifiers, declarator)).rstrip()
            if "DW_AT_type" not in target.attributes and operator == "*" and scoped:
                return f"void {pointer}"
            return self.qualified(inner, depth + 1, pointer, scoped=scoped)
        return None

    def callback(
        self, die: Any, depth: int, declarator: str, *, scoped: bool
    ) -> str | None:
        """Rebuild an indirect subroutine when it contains scoped nominal evidence."""
        params = []
        varargs = False
        for child in die.iter_children():
            if child.tag == "DW_TAG_formal_parameter":
                name = self.qualified(resolve_type_die(child, self.cu), depth + 1)
                scoped |= name is not None
                params.append(name or self.resolve_name(child) or "?")
            elif child.tag == "DW_TAG_unspecified_parameters":
                varargs = True
        suffix = function_type_suffix(
            params,
            varargs=varargs,
            convention=subroutine_calling_convention(die),
        )
        declarator = _with_postfix(declarator, suffix)
        if "DW_AT_type" not in die.attributes:
            return f"void {declarator}" if scoped else None
        result = self.qualified(
            resolve_type_die(die, self.cu), depth + 1, declarator, scoped=scoped
        )
        if result is not None or not scoped:
            return result
        # Preserve an opaque, already printable return type when inserting the
        # declarator cannot move type operators inside a suffix.
        opaque = self.resolve_name(die) or "?"
        if "(" in opaque or "[" in opaque:
            return None
        return f"{opaque} {declarator}"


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
    types = _SignatureTypes(cu, resolve_name)

    params = []
    object_seen = varargs = False
    for child in member.iter_children():
        if child.tag == "DW_TAG_formal_parameter":
            if child.offset == implicit.offset:
                object_seen = True
            else:
                params.append(types.component(child) or "?")
        elif child.tag == "DW_TAG_unspecified_parameters":
            varargs = True
    if not object_seen:
        return _MEMBER_POINTER
    suffix = function_type_suffix(
        params,
        varargs=varargs,
        convention=subroutine_calling_convention(member),
        qualifiers=qualifiers,
    )
    declarator = f"({owner}::*){suffix}"
    if result := types.qualified(resolve_type_die(member, cu), 0, declarator):
        return result
    result = resolve_name(member) or (
        "?" if "DW_AT_type" in member.attributes else "void"
    )
    return f"{result} {declarator}"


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
