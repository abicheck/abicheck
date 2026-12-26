# SPDX-License-Identifier: Apache-2.0
"""Whether a declaration is compiled into every consumer and never exported.

An inline function, an internal-linkage object, and a constant whose
initializer the header states are emitted in each consumer's own object file.
With no export in the library, no built client binds to the library for them,
so a change of one can break a rebuild only. The same holds for a template
instance the library does not export. An ``extern`` declaration that
the library merely fails to export is not such a definition: a client refers
to a symbol the library owes, and the caller must keep its binary grading.
"""

from __future__ import annotations

from .availability import FactStatus
from .declarations import Function, Variable
from .identity import InlineNamespace, Namespace, Record
from .mangled_name import (
    itanium_name_carries_template_arguments,
    itanium_scope_components,
)
from .member_kind import MemberKind
from .owner_recovery import is_mangled_identity
from .snapshot import AbiSnapshot
from .source_graph_query import itanium_has_internal_linkage
from .surface_facts import is_export_confirmed_absent, is_header_declared

__all__ = [
    "inline_exports_nothing",
    "is_free_function",
    "is_header_only_function",
    "is_header_only_variable",
    "is_internal_free_function",
    "is_internal_variable",
    "qualified_source_name",
]


def is_free_function(fn: Function) -> bool:
    """Proven not a class member; an unrecorded member kind proves nothing,
    except that C linkage with an unmangled symbol excludes a member."""
    fact = fn.member_kind_fact
    if fact is not None and fact.status is FactStatus.PRESENT:
        return fact.value is MemberKind.FREE
    return fn.is_extern_c and not is_mangled_identity(fn.mangled)


def is_internal_free_function(fn: Function) -> bool:
    """A file-scope ``static`` function: each including unit compiles its own."""
    return is_free_function(fn) and (
        fn.is_static or itanium_has_internal_linkage(fn.mangled)
    )


def inline_exports_nothing(old: Function, new: Function) -> bool:
    """Whether ``inline`` on *new* or *old* is no edit: the old function had no
    external linkage, so becoming inline takes no symbol from a client."""
    return is_internal_free_function(old) and (
        new.is_inline or is_internal_free_function(new)
    )


def is_template_instance(mangled: str) -> bool:
    """Whether *mangled* is an instantiation: a caller compiles its own copy
    from the header, or some library exports one."""
    return bool(itanium_name_carries_template_arguments(mangled))


def is_header_only_function(fn: Function | None) -> bool:
    """A non-virtual function each consumer compiles, and nothing exports."""
    return (
        fn is not None
        and (
            fn.is_inline
            or is_internal_free_function(fn)
            or is_template_instance(fn.mangled)
        )
        and not fn.is_virtual
        and is_header_declared(fn)
        and is_export_confirmed_absent(fn)
    )


def is_internal_variable(var: Variable) -> bool:
    """A file-scope ``static`` object. ``is_static`` on an object that has a
    mangled name can also mean a static data member, so the name decides."""
    return itanium_has_internal_linkage(var.mangled) or (
        var.is_static and var.mangled == var.name
    )


def is_header_only_variable(var: Variable | None, snapshot: AbiSnapshot) -> bool:
    """An object every consumer defines for itself, and nothing exports.

    ``is_static`` alone does not say so: on a class member it means a static
    data member, which owes a definition unless its header initializes it. One
    header backend records a constant's initializer on the variable, the other
    only in the snapshot's constant inventory.
    """
    if (
        var is None
        or not is_header_declared(var)
        or not is_export_confirmed_absent(var)
    ):
        return False
    if var.is_const and (
        var.value is not None
        or qualified_source_name(var) in snapshot.declarations.constants
    ):
        return True
    return is_internal_variable(var) or is_template_instance(var.mangled)


def qualified_source_name(decl: Function | Variable) -> str:
    """The scoped source name, without parameters and without linkage.

    The internal-linkage marker (``_ZN1nL1fEi``) stops the scope parser, so it
    is removed first: it says how the entity is linked, not what it is called.
    """
    if scoped := itanium_scope_components(_external_spelling(decl.mangled)):
        return "::".join(scoped)
    entity = decl.entity_id
    if "::" in decl.name or entity is None:
        return decl.name
    scope = [
        part.name
        for part in entity.scope
        if isinstance(part, (Namespace, InlineNamespace, Record))
    ]
    return "::".join((*scope, decl.name))


def _external_spelling(mangled: str) -> str:
    """*mangled* as it reads when the entity has external linkage."""
    if not itanium_has_internal_linkage(mangled) or "_GLOBAL__N_" in mangled:
        return mangled
    if mangled.startswith("_ZL"):
        return "_Z" + mangled[3:]
    index = 3
    while index < len(mangled):
        if mangled[index] == "L" and mangled[index + 1 : index + 2].isdigit():
            return mangled[:index] + mangled[index + 1 :]
        digits = index
        while digits < len(mangled) and mangled[digits].isdigit():
            digits += 1
        index = digits + int(mangled[index:digits]) if digits > index else index + 1
    return mangled
