# SPDX-License-Identifier: Apache-2.0
"""DWARF type spelling for C++ pointers to members."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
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


@dataclass(frozen=True)
class _SignatureTypes:
    cu: Any
    resolve_name: Callable[[Any], str | None]
    allow_callbacks: bool = False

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
    ) -> str | None:
        """Recover scoped nominal types, preserving the declarator's binding."""
        if target is None or depth > 8:
            return None
        tag = target.tag
        if tag in _RECORD_TAGS or tag == _ENUM:
            name = _scoped_name(target)
            if name and "::" in name:
                nominal = f"enum {name}" if tag == _ENUM else name
                return " ".join((*qualifiers, nominal, declarator)).rstrip()
            return None
        if (
            self.allow_callbacks
            and tag == "DW_TAG_subroutine_type"
            and declarator
            and not qualifiers
        ):
            return self.callback(target, depth, declarator)
        inner = resolve_type_die(target, self.cu)
        if tag == "DW_TAG_typedef":
            return self.qualified(inner, depth + 1, declarator, qualifiers)
        if qualifier := _SIGNATURE_QUALIFIERS.get(tag):
            return self.qualified(
                inner, depth + 1, declarator, (*qualifiers, qualifier)
            )
        if operator := _SIGNATURE_INDIRECTIONS.get(tag):
            pointer = " ".join((operator, *qualifiers, declarator)).rstrip()
            return self.qualified(inner, depth + 1, pointer)
        return None

    def callback(self, die: Any, depth: int, declarator: str) -> str | None:
        """Rebuild an indirect subroutine when it contains scoped nominal evidence."""
        return_types = _SignatureTypes(self.cu, self.resolve_name)
        ret = return_types.qualified(resolve_type_die(die, self.cu), depth + 1)
        found = ret is not None
        params = []
        varargs = False
        for child in die.iter_children():
            if child.tag == "DW_TAG_formal_parameter":
                name = self.qualified(resolve_type_die(child, self.cu), depth + 1)
                found |= name is not None
                params.append(name or self.resolve_name(child) or "?")
            elif child.tag == "DW_TAG_unspecified_parameters":
                varargs = True
        if not found:
            return None
        returns = (
            ret
            or self.resolve_name(die)
            or ("?" if "DW_AT_type" in die.attributes else "void")
        )
        # A callback returning another callable or an array reference needs
        # the outer declarator inserted inside that return type.
        if any(token in returns for token in ("(", "[")):
            return None
        return function_type_text(
            returns,
            params,
            pointer=False,
            varargs=varargs,
            convention=subroutine_calling_convention(die),
            declarator=declarator,
        )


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
    parameter_types = _SignatureTypes(cu, resolve_name, allow_callbacks=True)

    params = []
    object_seen = varargs = False
    for child in member.iter_children():
        if child.tag == "DW_TAG_formal_parameter":
            if child.offset == implicit.offset:
                object_seen = True
            else:
                params.append(parameter_types.component(child) or "?")
        elif child.tag == "DW_TAG_unspecified_parameters":
            varargs = True
    if not object_seen:
        return _MEMBER_POINTER
    return_type = _SignatureTypes(cu, resolve_name).component(member)
    return function_type_text(
        return_type or ("?" if "DW_AT_type" in member.attributes else "void"),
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
