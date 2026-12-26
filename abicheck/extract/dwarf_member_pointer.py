# SPDX-License-Identifier: Apache-2.0
"""DWARF type spelling for C++ pointers to members."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from ..dwarf_utils import (
    array_extents,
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
from .dwarf_optimizer_units import is_member_function_pointer, member_function
from .dwarf_template_names import declared_name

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
    "DW_TAG_restrict_type": "restrict",
    "DW_TAG_volatile_type": "volatile",
}
_SIGNATURE_INDIRECTIONS = {
    "DW_TAG_pointer_type": "*",
    "DW_TAG_reference_type": "&",
    "DW_TAG_rvalue_reference_type": "&&",
}
_ARRAY_BOUNDS = re.compile(r"(?:\[\d*\])+$")
_Size = TypeVar("_Size")


def is_member_pointer(die: Any) -> bool:
    """Whether *die* is a pointer to a member, in either spelling of one."""
    return die.tag == _MEMBER_POINTER or is_member_function_pointer(die)


def is_indirect(die: Any) -> bool:
    return die.tag in INDIRECT_TYPE_TAGS or is_member_function_pointer(die)


def scoped_die_name(die: Any) -> str | None:
    """Return the name proved by a DIE and its enclosing lexical scopes."""
    try:
        components: list[str] = []
        while die is not None and die.tag not in _ROOT_TAGS:
            if "DW_AT_specification" in die.attributes:
                # Defined outside its scope: only the declaration is inside it.
                die = resolve_die_ref(die, "DW_AT_specification", die.cu)
            if components and die.tag not in _SCOPE_TAGS:
                return None
            if not (name := declared_name(die)):
                return None
            components.append(name)
            die = die.get_parent()
    except Exception:  # noqa: BLE001 - incomplete parent links are unknown
        return None
    return "::".join(reversed(components))


def scoped_template_member_type(member: Any, cu: Any, spelling: str) -> str | None:
    """Read the scope of a direct specialization field from the referenced DIE."""
    if "<" not in spelling:
        return None
    try:
        target = resolve_die_ref(member, "DW_AT_type", cu)
    except Exception:  # noqa: BLE001 - incomplete type links are unknown
        return None
    if target is not None and target.tag in _RECORD_TAGS:
        return scoped_die_name(target)
    return None


def _member_of(die: Any, cu: Any) -> tuple[Any, str | None]:
    """The type of the member *die* points to, and its class's name."""
    try:
        if die.tag == _MEMBER_POINTER:
            inner = resolve_type_die(die, cu)
            return inner, _record_name(
                resolve_die_ref(die, "DW_AT_containing_type", cu)
            )
        inner, owner = member_function(die, cu)
        return inner, _record_name(owner)
    except Exception:  # noqa: BLE001 - incomplete owner links are unknown
        return None, None


def _record_name(owner: Any) -> str | None:
    return (
        scoped_die_name(owner)
        if owner is not None and owner.tag in _RECORD_TAGS
        else None
    )


def _with_postfix(declarator: str, suffix: str) -> str:
    """Group a prefix operator before appending an array or function suffix."""
    if declarator and not declarator.startswith(("(", "[")):
        declarator = f"({declarator})"
    return declarator + suffix


@dataclass(frozen=True)
class _SignatureTypes:
    cu: Any
    resolve_name: Callable[[Any], str | None]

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
        if is_member_pointer(target):
            return self.member_pointer(target, depth, declarator, qualifiers)
        if tag in _RECORD_TAGS or tag == _ENUM:
            name = scoped_die_name(target)
            if name and (scoped or "::" in name):
                nominal = f"enum {name}" if tag == _ENUM else name
                return " ".join((*qualifiers, nominal, declarator)).rstrip()
            return None
        if tag == "DW_TAG_base_type" and scoped:
            return " ".join((*qualifiers, base_type_name(target), declarator)).rstrip()
        if tag == "DW_TAG_subroutine_type" and declarator and not qualifiers:
            return self.subroutine(target, depth, declarator, scoped=scoped)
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

    def member_pointer(
        self, die: Any, depth: int, declarator: str, qualifiers: tuple[str, ...]
    ) -> str | None:
        """Prefix the owner at the member-pointer DIE which supplies it."""
        inner, owner = _member_of(die, self.cu)
        member = unwrap_cv_typedef(inner, self.cu)
        if member is None or not owner:
            return None
        nested = bool(declarator)
        declarator = " ".join((f"{owner}::*", *qualifiers, declarator)).rstrip()
        if member.tag == "DW_TAG_subroutine_type":
            return self.subroutine(
                member, depth, declarator, member=True, scoped=nested
            )
        if result := self.qualified(inner, depth + 1, declarator, scoped=nested):
            return result
        if nested or not (name := self.resolve_name(die)):
            return None
        if member.tag == "DW_TAG_array_type" and (bounds := _ARRAY_BOUNDS.search(name)):
            tail = _with_postfix(declarator, bounds[0])
            return f"{name[: bounds.start()].rstrip()} {tail}"
        return f"{name} {declarator}"

    def subroutine(  # noqa: PLR0911
        self,
        die: Any,
        depth: int,
        declarator: str,
        *,
        member: bool = False,
        scoped: bool,
    ) -> str | None:
        """Compose a function suffix, consuming the implicit object of a member."""
        object_offset = None
        qualifiers: tuple[str, ...] = ()
        top_level_member = member and not scoped
        if member:
            signature = member_pointer_qualifiers(die, self.cu)
            if signature is None:
                return None
            implicit, qualifiers = signature
            object_offset = implicit.offset

        params = []
        object_seen = not member
        varargs = False
        for child in die.iter_children():
            if child.tag == "DW_TAG_formal_parameter":
                if member and child.offset == object_offset:
                    object_seen = True
                    continue
                name = self.qualified(resolve_type_die(child, self.cu), depth + 1)
                scoped |= name is not None and not top_level_member
                params.append(name or self.resolve_name(child) or "?")
            elif child.tag == "DW_TAG_unspecified_parameters":
                varargs = True
        if not object_seen:
            return None
        suffix = function_type_suffix(
            params,
            varargs=varargs,
            convention=subroutine_calling_convention(die),
            qualifiers=qualifiers,
        )
        declarator = _with_postfix(declarator, suffix)
        if "DW_AT_type" not in die.attributes:
            return f"void {declarator}" if scoped or top_level_member else None
        result = self.qualified(
            resolve_type_die(die, self.cu), depth + 1, declarator, scoped=scoped
        )
        if result is not None or not (scoped or top_level_member):
            return result
        # Preserve an opaque, already printable return type when inserting the
        # declarator cannot move type operators inside a suffix.
        opaque = self.resolve_name(die) or "?"
        if not top_level_member and ("(" in opaque or "[" in opaque):
            return None
        return f"{opaque} {declarator}"


def indirect_type_name(
    die: Any, cu: Any, resolve_name: Callable[[Any], str | None]
) -> str:
    if not is_member_pointer(die):
        return pointer_or_subroutine_spelling(die, cu, resolve_name)
    return _SignatureTypes(cu, resolve_name).qualified(die, 0) or _MEMBER_POINTER


def typedef_info(
    die: Any, cu: Any, name: str, inner: tuple[str, _Size]
) -> tuple[str, _Size]:
    """Use the decoded member pointer for signatures while retaining typedef declarations."""
    if name and "::*" in inner[0]:
        target = unwrap_cv_typedef(die, cu)
        if target is not None and is_member_pointer(target):
            return inner
    return (name or inner[0], inner[1])


def qualify_member_pointer(
    die: Any, cu: Any, name: str, resolve_name: Callable[[Any], str | None]
) -> str | None:
    """Place the qualifier using the wrapped DIE, including repeated owners."""
    if "::*" not in name or die.tag not in _SIGNATURE_QUALIFIERS:
        return None
    target = unwrap_cv_typedef(resolve_type_die(die, cu), cu)
    if target is None or not is_member_pointer(target):
        return None
    return _SignatureTypes(cu, resolve_name).qualified(die, 0) or _MEMBER_POINTER
