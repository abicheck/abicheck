# SPDX-License-Identifier: Apache-2.0
"""Recognize header declarations whose linker identity is local to a TU."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ...model.name_decoration.macho_underscore import decode_itanium
from .castxml.names import _mangled_name_is_local_linkage
from .scope_segments import entity_is_record_member

if TYPE_CHECKING:
    from ...model.declarations import Function, Variable


def _has_local_linkage_mangling(mangled: str) -> bool:
    mangled = decode_itanium(mangled)
    return _mangled_name_is_local_linkage(mangled) or "_GLOBAL__N_" in mangled


def _has_local_linkage(
    name: str, mangled: str, *, is_static: bool, is_extern_c: bool, is_member: bool
) -> bool:
    # A declaration under an extern "C" block can still be a C++ member
    # with ordinary external linkage. Its Itanium spelling takes precedence.
    if mangled == name or (
        is_extern_c and not decode_itanium(mangled).startswith("_Z")
    ):
        return is_static and not is_member
    return _has_local_linkage_mangling(mangled)


def function_has_local_linkage(fn: Function) -> bool:
    return _has_local_linkage(
        fn.name,
        fn.mangled,
        is_static=fn.is_static,
        is_extern_c=fn.is_extern_c,
        is_member=entity_is_record_member(fn.entity_id),
    )


def variable_has_local_linkage(var: Variable) -> bool:
    return _has_local_linkage(
        var.name,
        var.mangled,
        is_static=var.is_static,
        is_extern_c=var.entity_id is not None and var.entity_id.extra == ("extern_c",),
        is_member=entity_is_record_member(var.entity_id),
    )
